#!/usr/bin/env python3
"""
Solution using OR-Tools CVRP + ALNS optimization
Based on the Jupyter notebook or_tools+alns.ipynb

Usage:
python solution_ortools_alns.py --orders ml_ozon_logistic_dataSetOrders.json --couriers ml_ozon_logistic_dataSetCouriers.json --durations_json ml_ozon_logistic_dataDurations.json --durations_db durations.sqlite --output solution.json
"""

import argparse
import json
import sqlite3
import time
import numpy as np
from pathlib import Path
from functools import lru_cache
from collections import defaultdict, Counter
from typing import List, Dict, Tuple, Optional
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from ortools.linear_solver import pywraplp
import tqdm
from ledovsky.tsp import ortools_tsp, nn_sequence
from ledovsky.data import Data, ram_mb
from ledovsky.models import Pack, Route, Packs
from ledovsky.insert import insertion
from ledovsky.alns import apply_alns
from src.distance_matrix import DistanceMatrix

WAREHOUSE_ID = 0
MAX_WORK_TIME = 13 * 3600
PENALTY = 3000
DEFAULT_SERVICE_TIME = 300


def connect_db(db_path):
    """Connect to SQLite database with optimized settings"""
    uri = f"file:{Path(db_path).as_posix()}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=OFF;")
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-524288;")
    conn.execute("PRAGMA query_only=ON;")
    conn.execute("PRAGMA mmap_size=30000000000;")
    conn.execute("PRAGMA locking_mode=EXCLUSIVE;")
    return conn


class OptimizedDistanceManager:
    """Оптимизированный менеджер для работы с матрицами расстояний"""
    
    def __init__(self, order_distances_path: str, mp_distances_path: str = None, order_id_map_path: str = None):
        """
        Инициализация менеджера расстояний
        
        Args:
            order_distances_path: путь к бинарной матрице расстояний между заказами
            mp_distances_path: путь к бинарной матрице расстояний между микрополигонами
            order_id_map_path: путь к файлу маппинга ID заказов
        """
        print("Loading distance matrices...")
        self.order_matrix = DistanceMatrix(order_distances_path)
        print(f"Order distance matrix loaded: {self.order_matrix.rows}x{self.order_matrix.cols}")
        
        if mp_distances_path and Path(mp_distances_path).exists():
            self.mp_matrix = DistanceMatrix(mp_distances_path)
            print(f"Micropolygon distance matrix loaded: {self.mp_matrix.rows}x{self.mp_matrix.cols}")
        else:
            self.mp_matrix = None
            print("Micropolygon distance matrix not found, will use fallback")
        
        # Загружаем маппинг ID заказов
        self.order_id_to_index = {}
        if order_id_map_path and Path(order_id_map_path).exists():
            with open(order_id_map_path, 'r') as f:
                for index, line in enumerate(f):
                    order_id = int(line.strip())
                    self.order_id_to_index[order_id] = index
            print(f"Loaded order ID mapping: {len(self.order_id_to_index)} orders")
        else:
            print("Order ID mapping not found, using direct mapping")
        
        # Кэш для часто используемых расстояний
        self._distance_cache = {}
    
    @lru_cache(maxsize=10000)
    def get_order_distance(self, from_idx: int, to_idx: int) -> int:
        """Получить расстояние между заказами по индексам"""
        return self.order_matrix.dist(from_idx, to_idx)
    
    def get_mp_distance(self, from_mp: int, to_mp: int) -> int:
        """Получить расстояние между микрополигонами"""
        if self.mp_matrix is not None:
            return self.mp_matrix.dist(from_mp, to_mp)
        else:
            # Fallback: использовать максимальное расстояние
            return 10000
    
    def build_cvrp_distance_matrix(self, mpids: List[int], mpid_to_id_from: Dict[int, int], 
                                 mpid_to_id_to: Dict[int, int]) -> np.ndarray:
        """
        Построить матрицу расстояний для CVRP на основе микрополигонов
        
        Args:
            mpids: список ID микрополигонов
            mpid_to_id_from: маппинг mp_id -> id первого заказа
            mpid_to_id_to: маппинг mp_id -> id последнего заказа
            
        Returns:
            numpy array с матрицей расстояний
        """
        ids = [0] + mpids  # 0 = склад
        n = len(ids)
        dist_matrix = np.full((n, n), np.inf)
        
        print(f"Building CVRP distance matrix {n}x{n}...")
        
        for i in tqdm.tqdm(range(n), desc="Building distance matrix"):
            for j in range(n):
                if i == j:
                    dist_matrix[i, j] = 0
                else:
                    if i == 0:  # от склада
                        from_id = WAREHOUSE_ID
                    else:
                        from_id = mpid_to_id_to[ids[i]]
                    
                    if j == 0:  # к складу
                        to_id = WAREHOUSE_ID
                    else:
                        to_id = mpid_to_id_from[ids[j]]
                    
                    # Используем предвычисленную матрицу с правильным маппингом
                    if from_id == WAREHOUSE_ID:
                        from_idx = 0
                    else:
                        from_idx = self.order_id_to_index.get(from_id, from_id)
                    
                    if to_id == WAREHOUSE_ID:
                        to_idx = 0
                    else:
                        to_idx = self.order_id_to_index.get(to_id, to_id)
                    
                    dist_matrix[i, j] = self.get_order_distance(from_idx, to_idx)
        
        return dist_matrix
    
    def get_distance_between_orders(self, order1_id: int, order2_id: int) -> int:
        """Получить расстояние между двумя заказами по их ID"""
        if order1_id == WAREHOUSE_ID:
            idx1 = 0
        else:
            idx1 = self.order_id_to_index.get(order1_id, order1_id)
        
        if order2_id == WAREHOUSE_ID:
            idx2 = 0
        else:
            idx2 = self.order_id_to_index.get(order2_id, order2_id)
        
        return self.get_order_distance(idx1, idx2)


def solve_cvrp_distance_plus_demand(
    distance_matrix,
    demands,
    num_vehicles,
    max_cost,
    depot=0,
    include_demand_at_depot=False,
    time_limit_sec=10,
    first_solution_strategy=routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC,
    metaheuristic=routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH,
    fixed_assignments=None,
):
    """
    Solve CVRP with distance + demand constraints using OR-Tools
    
    fixed_assignments: dict, e.g. {1: 0, 2: 0, 5: 1}
        - nodes 1 and 2 must be served by vehicle 0,
        - node 5 by vehicle 1.
    """
    start_time = time.time()
    n = len(distance_matrix)

    # 1) Index Manager
    manager = pywrapcp.RoutingIndexManager(n, num_vehicles, depot)

    # 2) Routing Model
    routing = pywrapcp.RoutingModel(manager)

    # --- Cost optimization: distance only ---
    def distance_cb(from_index, to_index):
        f = manager.IndexToNode(from_index)
        t = manager.IndexToNode(to_index)
        return int(distance_matrix[f][t])

    distance_index = routing.RegisterTransitCallback(distance_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(distance_index)

    # --- Constraint: (distance + demand) as separate dimension ---
    def dd_cb(from_index, to_index):
        f = manager.IndexToNode(from_index)
        t = manager.IndexToNode(to_index)
        val = int(distance_matrix[f][t])
        if include_demand_at_depot or t != depot:
            val += int(demands[t])
        return val

    dd_index = routing.RegisterTransitCallback(dd_cb)
    routing.AddDimension(
        dd_index,
        0,
        int(max_cost),
        True,
        "DistanceDemand"
    )

    # Fix some nodes to specific routes
    if fixed_assignments:
        for node, vehicle_ids in fixed_assignments.items():
            index = manager.NodeToIndex(node)
            if isinstance(vehicle_ids, (list, tuple, set)):
                routing.VehicleVar(index).SetValues(list(vehicle_ids))
            else:
                routing.VehicleVar(index).SetValue(vehicle_ids)

    # 3) Search parameters
    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.first_solution_strategy = first_solution_strategy
    search_parameters.use_full_propagation = False
    if metaheuristic is not None:
        search_parameters.local_search_metaheuristic = metaheuristic
    if time_limit_sec is not None:
        search_parameters.time_limit.seconds = int(time_limit_sec)

    # 4) Solve
    solution = routing.SolveWithParameters(search_parameters)
    if not solution:
        print("No solution found.")
        return None, None, None, None

    # 5) Extract routes and metrics
    routes = []
    total_distance = 0
    total_dd = 0
    per_vehicle = []

    for vehicle_id in range(num_vehicles):
        index = routing.Start(vehicle_id)
        route_nodes = [manager.IndexToNode(index)]
        route_distance = 0
        route_dd = 0

        while not routing.IsEnd(index):
            next_index = solution.Value(routing.NextVar(index))
            f = manager.IndexToNode(index)
            t = manager.IndexToNode(next_index)

            arc_distance = int(distance_matrix[f][t])
            route_distance += arc_distance

            arc_dd = arc_distance + (int(demands[t]) if (include_demand_at_depot or t != depot) else 0)
            route_dd += arc_dd

            route_nodes.append(t)
            index = next_index

        routes.append(route_nodes)
        per_vehicle.append((route_nodes, route_distance, route_dd))
        total_distance += route_distance
        total_dd += route_dd

    elapsed = time.time() - start_time
    print(f"CVRP solved in {elapsed:.2f} sec.")
    print(f"Total distance: {total_distance}")
    print(f"Total (distance + demand): {total_dd}")

    return total_distance, [route[1:-1] for route in routes]


@lru_cache(maxsize=200000)
def route_dist(route: tuple, distance_manager=None):
    """Calculate route distance using optimized distance manager or cached function"""
    dist = 0
    for i in range(len(route) - 1):
        if route[i] == route[i+1]:
            d = 0
        else:
            if distance_manager is not None:
                # Use optimized distance manager
                d = distance_manager.get_distance_between_orders(route[i], route[i+1])
            else:
                # Fallback to SQLite
                d = cur.execute("SELECT d FROM dists WHERE f = ? AND t = ?", (route[i], route[i+1])).fetchone()[0]
        dist += d
    return dist


def courier_total_time_for_route(courier, route_mpids, mpid_counts):
    """Calculate total service time for a courier on a route"""
    total = 0
    for mpid in route_mpids:
        st_list = courier.get("ServiceTimeInMps", [])
        st_entry = next((st for st in st_list if st["MpID"] == mpid), None)
        if st_entry:
            total += st_entry["ServiceTime"] * mpid_counts.get(mpid, 1)
        else:
            total += 300  # penalty if courier doesn't serve MpId
    return total


def save_routes_to_json_optimized_single_assignment(route_dists, orders_data, couriers_file, accepted_couriers=None, distance_manager=None):
    """
    Assign couriers to routes considering individual ServiceTime.
    Each courier can get only one route.
    """
    route_dists_new = []
    final_solutions = [r[1] for r in route_dists]
    
    # Load couriers
    with open(couriers_file, "r", encoding="utf-8") as f:
        couriers_data = json.load(f)
    couriers = couriers_data["Couriers"]

    # Restore id -> mpid and mpid -> id
    id_to_mpid = {}
    mpid_to_ids = defaultdict(list)
    for o in orders_data.values():
        mpid = o["MpId"]
        oid = o["ID"]
        id_to_mpid[oid] = mpid
        mpid_to_ids[mpid].append(oid)

    # Count orders per MpId
    mpid_counts = {mpid: len(ids) for mpid, ids in mpid_to_ids.items()}
    
    for i, route_ids in enumerate(final_solutions):
        # Unique MpIds in route
        route_mpids = set(id_to_mpid.get(oid, 0) for oid in route_ids if id_to_mpid.get(oid, 0) != 0)
        
        # Find candidates
        candidates = []
        for c in couriers:
            if accepted_couriers is None or c["ID"] not in accepted_couriers:
                total_time = courier_total_time_for_route(c, route_mpids, mpid_counts)
                candidates.append((c, total_time))

        if candidates:
            # Select courier with minimum total load
            selected, total_time = min(candidates, key=lambda x: x[1])
            cid = selected["ID"]
            # Remove selected courier so he won't be assigned again
            couriers = [c for c in couriers if c["ID"] != cid]
        else:
            cid = None
            
        route_distance = route_dist(tuple(route_ids), distance_manager)
        if total_time + route_distance >= 43200:
            print(cid)
            print(total_time, route_distance)
            print(total_time + route_distance)
            
        route_dists_new.append((total_time + route_distance, route_ids, cid))

    return sorted(route_dists_new)[::-1]


def build_baseline_routes(filename='routes_first_step.json', timelimit=20, mpid_to_inter_dist=None, mpid_to_seq=None, orders_data=None, distance_manager=None):
    """Build baseline routes using CVRP"""
    
    np.fill_diagonal(dist_matrix, 0)
    
    mpid_counts = Counter(o["MpId"] for o in orders_data.values())
    
    mpid_services = defaultdict(list)
    for courier in couriers_data["Couriers"]:
        for st in courier.get("ServiceTimeInMps", []):
            mpid_services[st["MpID"]].append((st["ServiceTime"], courier["ID"]))
    
    stupid_mpid = 0
    optimal_couriers = defaultdict(list)
    c = 0
    for mpid, services in mpid_services.items():
        services_sorted = sorted(services)
        if services_sorted[0][0] < services_sorted[-1][0]:
            k = 0
            while services_sorted[k][0] == services_sorted[0][0]:
                optimal_couriers[services_sorted[k][1]].append(mpid)
                k += 1
            c += 1
        else:
            stupid_mpid += 1
    
    inverted = {}
    for k, values in optimal_couriers.items():
        for v in values:
            inverted.setdefault(v, []).append(k)
    
    courier_ids = [courier["ID"] for courier in couriers_data["Couriers"]]
    
    mpid_to_idx = {}
    for i, m in enumerate(mpids):
        mpid_to_idx[m] = i
    
    fixed = defaultdict(list)
    counter = 0
    good_cids = []
    for m, cids in inverted.items():
        if len(cids) < 20:
            for cid in cids:
                good_cids.append(cid)
    good_cids = list(set(good_cids))
    
    courier_to_idx = {}
    for i, m in enumerate(good_cids):
        courier_to_idx[m] = i
        
    for m, cids in inverted.items():
        if len(cids) < 5:
            for cid in cids:
                fixed[mpid_to_idx[m]+1].append(courier_to_idx[cid])
    
    demand = [0]

    mpid_service_fixed = {}
    for mpid, services in mpid_services.items():
        services_sorted = sorted(services)
        if mpid_to_idx[mpid]+1 in list(fixed.keys()):
            mpid_service_fixed[mpid] = services_sorted[0][0]
        else:
            mpid_service_fixed[mpid] = services_sorted[-1][0]
    
    for mpid in mpids:
        mp_orders = [o for o in orders_data.values() if o["MpId"] == mpid]
        tsp_len = mpid_to_inter_dist[mpid]
        service_time = mpid_service_fixed.get(mpid, 300)
        total_service_time = service_time * mpid_counts[mpid]
        demand.append(tsp_len + total_service_time)
    
    demand = np.array(demand)
    total_distance, routes = solve_cvrp_distance_plus_demand(
        dist_matrix.astype(int).tolist(),
        list(demand), 280, 43200, time_limit_sec=timelimit, fixed_assignments=fixed
    )
    
    final_solutions = []

    mpid_to_ids = defaultdict(list)
    id_to_mpid = {}
    
    for o in orders_data.values():
        mpid = o["MpId"]
        oid = o["ID"]
        mpid_to_ids[mpid].append(oid)
        id_to_mpid[oid] = mpid
    
    for ID in range(len(routes)):
        route = list(routes[ID])
        ids_in_route = []
        for rid in route:
            mpid = mpids[rid-1]
            ids_in_route.extend(mpid_to_seq[mpid])
        final_solutions.append([0]+ids_in_route+[0])
    
    accepted_couriers = []
    accepted_routes = []
    accepted_routes_dirty = [final_solutions[i] for i in range(len(good_cids))]
    
    for i, r in enumerate(accepted_routes_dirty):
        if r[1] != 0:
            accepted_routes.append(r)
            accepted_couriers.append(good_cids[i])
    
    route_dists = [(route_dist(tuple(route), distance_manager), route) for route in final_solutions[len(good_cids):]]
    route_dists = [r for r in route_dists if r[1][1] != 0]
    route_dists = sorted(route_dists)[::-1]
    
    route_dists_new = save_routes_to_json_optimized_single_assignment(route_dists, orders_data, couriers_file, accepted_couriers, distance_manager)
    
    for tt, route, cid in route_dists_new:
        accepted_routes.append(route)
        accepted_couriers.append(cid)
    
    routes_assignment = []
    for cid, route_ids in zip(accepted_couriers, accepted_routes):
        routes_assignment.append({
            "courier_id": cid,
            "route": route_ids
        })
    
    with open(filename, "w", encoding="utf-8") as f:
        json.dump({"routes": routes_assignment}, f, ensure_ascii=False, indent=2)


def optimize_courier_assignment(final_solutions, orders_data, couriers_data):
    """
    Assign couriers to routes considering individual ServiceTime using assignment problem.
    Each courier can get only one route.
    """
    # Restore id -> mpid and mpid -> id
    id_to_mpid = {}
    mpid_to_ids = defaultdict(list)
    for o in orders_data.values():
        mpid = o["MpId"]
        oid = o["ID"]
        id_to_mpid[oid] = mpid
        mpid_to_ids[mpid].append(oid)

    mpid_counts = {mpid: len(ids) for mpid, ids in mpid_to_ids.items()}
    couriers = couriers_data["Couriers"]
    
    num_couriers = len(couriers)
    num_routes = len(final_solutions)
    
    cost_matrix = np.zeros((num_couriers, num_routes))
    
    for i, courier in enumerate(couriers):
        for j, route_ids in enumerate(final_solutions):
            route_mpids = set(id_to_mpid.get(oid, 0) for oid in route_ids if id_to_mpid.get(oid, 0) != 0)
            cost_matrix[i][j] = courier_total_time_for_route(courier, route_mpids, mpid_counts)
    
    solver = pywraplp.Solver.CreateSolver('SCIP')
    
    x = {}
    for i in range(num_couriers):
        for j in range(num_routes):
            x[i, j] = solver.IntVar(0, 1, f'x[{i},{j}]')

    for j in range(num_routes):
        solver.Add(sum(x[i, j] for i in range(num_couriers)) == 1, f'must_assign_route_{j}')

    for i in range(num_couriers):
        solver.Add(sum(x[i, j] for j in range(num_routes)) <= 1, f'courier_{i}_limit')

    solver.Minimize(solver.Sum(x[i, j] * cost_matrix[i][j] for i in range(num_couriers) for j in range(num_routes)))
    
    status = solver.Solve()
    
    routes_assignment = []
    assigned_couriers = set()
    
    if status == pywraplp.Solver.OPTIMAL:
        for j in range(num_routes):
            for i in range(num_couriers):
                if x[i, j].solution_value() > 0.5:
                    routes_assignment.append({
                        "courier_id": couriers[i]["ID"],
                        "route": final_solutions[j]
                    })
                    assigned_couriers.add(couriers[i]["ID"])
                    break
            else:
                routes_assignment.append({
                    "courier_id": None,
                    "route": final_solutions[j]
                })
    
    return routes_assignment


def save_routes_to_json_optimized(solution_filename, orders_data, couriers_file, filename="routes.json"):
    """Optimal courier assignment to routes using assignment problem."""
    with open(couriers_file, "r", encoding="utf-8") as f:
        couriers_data = json.load(f)

    with open(solution_filename, 'r') as f:
        final_json = json.load(f)

    for_opt = []
    for row in final_json['routes']:
        if row['route'] != [0, 0]:
            for_opt.append(row['route'])
    
    routes_assignment = optimize_courier_assignment(for_opt, orders_data, couriers_data)
    
    with open(filename, "w", encoding="utf-8") as f:
        json.dump({"routes": routes_assignment}, f, ensure_ascii=False, indent=2)


def print_routes_stats(routes: Dict[int, Route], unassigned: List[Pack]):
    """Print statistics about routes"""
    total_time = 0
    inner_dist = 0
    intra_dist = 0
    service_time = 0
    for cid, route in routes.items():
        total_time += route.total_time
        inner_dist += route.inter_dist
        intra_dist += route.intra_dist
        service_time += route.service_time
    
    penalty = PENALTY * sum(p.size for p in unassigned)
    print(f"Total time: {total_time}s")
    print(f"Inter-route distance: {inner_dist}")
    print(f"Intra-route distance: {intra_dist}")
    print(f"Total service time: {service_time}s")
    print(f"Penalty: {penalty}s")


def routes_to_output(routes: Dict[int, Route]) -> Dict:
    """Convert routes to output format"""
    full_routes = []
    for cid, route in routes.items():
        orders = []
        for pack in route.seq:
            orders.extend(pack.seq)
        full_routes.append(
            {"courier_id": cid, "route": [WAREHOUSE_ID] + orders + [WAREHOUSE_ID]}
        )
    output = {"routes": full_routes}
    return output


def main():
    parser = argparse.ArgumentParser(description="OR-Tools + ALNS solution for logistics optimization")
    parser.add_argument("--orders", required=True, help="Path to orders JSON file")
    parser.add_argument("--couriers", required=True, help="Path to couriers JSON file")
    parser.add_argument("--durations_json", required=True, help="Path to durations JSON file")
    parser.add_argument("--durations_db", required=True, help="Path to durations SQLite database")
    parser.add_argument("--output", required=True, help="Output solution file path")
    parser.add_argument("--order_distances", default="data/processed/order_distances.bin", 
                       help="Path to binary order distance matrix")
    parser.add_argument("--mp_distances", default="data/processed/mp_dist_avg.bin", 
                       help="Path to binary micropolygon distance matrix")

    args = parser.parse_args()

    print("Loading data...")
    
    # Load orders and couriers
    global orders, couriers_data, couriers_file
    orders = json.loads(Path(args.orders).read_text(encoding="utf-8"))
    with open(args.couriers, "r", encoding="utf-8") as f:
        couriers_data = json.load(f)
    couriers_file = args.couriers
    
    # Create data object from ledovsky
    data = Data(
        args.orders,
        args.couriers,
        args.durations_json,
        args.durations_db,
        'routes.json',
    )
    
    # Initialize optimized distance manager
    distance_manager = OptimizedDistanceManager(
        order_distances_path=args.order_distances,
        mp_distances_path=args.mp_distances,
        order_id_map_path="data/processed/order_id_map.txt"
    )
    
    # Connect to database (fallback for compatibility)
    global conn, cur
    conn = connect_db(args.durations_db)
    cur = conn.cursor()
    
    print("Building micro-polygon packs...")
    
    # Build micro-polygon packs
    mp_orders = defaultdict(list)
    for oid, o in data.orders.items():
        if oid == 0:
            continue
        mp_orders[o["MpId"]].append(oid)

    packs = []
    inter_dist_total_before = 0
    inter_dist_total = 0
    
    mpid_to_inter_dist = {}
    mpid_to_id_from = {}
    mpid_to_id_to = {}
    mpid_to_seq = {}
    
    mpid_to_id_to[0] = 0
    mpid_to_id_from[0] = 0
    
    for idx, (mpid, ids) in enumerate(mp_orders.items()):
        seq = nn_sequence(ids, data)
        inter_dist_total_before += data.seq_dist(seq)
        seq = ortools_tsp([0] + seq, data, keep_last=False)[1:]
        inter_dist = data.seq_dist(seq)
        inter_dist_total += data.seq_dist(seq)
        dist_to_from = data.safe_dist(WAREHOUSE_ID, seq[0]) + data.safe_dist(seq[-1], WAREHOUSE_ID)
        packs.append(Pack(idx, mpid, seq, inter_dist, dist_to_from, data.mp_stats))
        mpid_to_inter_dist[mpid] = inter_dist
        id_from = seq[0]
        id_to = seq[-1]
        mpid_to_id_from[mpid] = id_from
        mpid_to_id_to[mpid] = id_to
        mpid_to_seq[mpid] = seq
    
    print("Building distance matrix...")
    
    # Build distance matrix for CVRP using optimized manager
    global mpids, dist_matrix
    mpids = list({o["MpId"] for o in data.orders.values() if o["MpId"] != 0})
    
    # Use optimized distance manager to build matrix
    dist_matrix = distance_manager.build_cvrp_distance_matrix(mpids, mpid_to_id_from, mpid_to_id_to)
    
    print(f"Distance matrix shape: {dist_matrix.shape}")
    
    # Step 1: Build baseline routes
    print("Step 1: Building baseline routes...")
    build_baseline_routes(filename='routes_first_step.json', timelimit=20, 
                         mpid_to_inter_dist=mpid_to_inter_dist, mpid_to_seq=mpid_to_seq, orders_data=data.orders, distance_manager=distance_manager)
    
    # Load first step results
    with open('routes_first_step.json', "r", encoding="utf-8") as f:
        data_d = json.load(f)
    
    routes_assignment = data_d["routes"]
    accepted_couriers = [r["courier_id"] for r in routes_assignment]
    accepted_routes = [r["route"] for r in routes_assignment]
    
    # Filter couriers for next step
    couriers_data["Couriers"] = [c for c in couriers_data["Couriers"] if c["ID"] in accepted_couriers]
    
    # Step 2: Optimize with reduced courier set
    print("Step 2: Optimizing with reduced courier set...")
    build_baseline_routes(filename='routes_second_step.json', timelimit=40,
                         mpid_to_inter_dist=mpid_to_inter_dist, mpid_to_seq=mpid_to_seq, orders_data=data.orders, distance_manager=distance_manager)
    
    # Step 3: Optimize courier assignment
    print("Step 3: Optimizing courier assignment...")
    save_routes_to_json_optimized("routes_second_step.json", data.orders, args.couriers, "routes_third_step.json")
    
    # Load final routes
    with open("routes_third_step.json", "r", encoding="utf-8") as f:
        data_d = json.load(f)
    
    routes_assignment = data_d["routes"]
    accepted_couriers = [r["courier_id"] for r in routes_assignment]
    accepted_routes = [r["route"] for r in routes_assignment]
    
    # Convert to ledovsky format for ALNS
    print("Converting to ledovsky format...")
    
    id_to_mpid = {}
    mpid_to_ids = defaultdict(list)
    for o in data.orders.values():
        mpid = o["MpId"]
        oid = o["ID"]
        id_to_mpid[oid] = mpid
        mpid_to_ids[mpid].append(oid)
    
    routes: Dict[int, Route] = {}
    all_packs = []
    for i, (cid, r) in enumerate(zip(accepted_couriers, accepted_routes)):
        r = r[1:-1]
        packs = []
        mpid = -1
        idx = 0
        for id_ord in r:
            new_mpid = id_to_mpid[id_ord]
            if new_mpid != mpid:
                if mpid != -1:
                    inter_dist = data.seq_dist(seq)
                    dist_to_from = data.safe_dist(WAREHOUSE_ID, seq[0]) + data.safe_dist(seq[-1], WAREHOUSE_ID)
                    packs.append(Pack(idx, mpid, seq, inter_dist, dist_to_from, data.mp_stats))
                    all_packs.append(Pack(idx, mpid, seq, inter_dist, dist_to_from, data.mp_stats))
                    idx += 1
                mpid = new_mpid
                seq = [id_ord]
            else:
                seq.append(id_ord)
        inter_dist = data.seq_dist(seq)
        dist_to_from = data.safe_dist(WAREHOUSE_ID, seq[0]) + data.safe_dist(seq[-1], WAREHOUSE_ID)
        packs.append(Pack(idx, mpid, seq, inter_dist, dist_to_from, data.mp_stats))
        all_packs.append(Pack(idx, mpid, seq, inter_dist, dist_to_from, data.mp_stats))
        idx += 1
        
        route = Route(seq=packs)
        route.update_metrics(cid, data)
        routes[cid] = route
    
    print_routes_stats(routes, unassigned=[])
    
    # Build packs for ALNS
    packs_for_alns = Packs.build(all_packs, data, {})
    
    # Apply ALNS
    config = {
        "l_max": 4,
        "avg_n_removed": 12,
        "alpha": 0.5,  # ruin split rate
        "beta": 0.99,  # split depth (1 -> depth is max, 0 -> depth is 1)
        "gamma": 0.01,  # insert blink rate
        "seed": 100,
        "num_iterations": 10000,
        "tsp": True,
    }
    
    print("Apply ALNS...")
    routes, unassigned = apply_alns(packs_for_alns, routes, data, unassigned=[], config=config)
    print_routes_stats(routes, unassigned=[])
    
    # Convert to output format
    solution = routes_to_output(routes)
    
    # Apply TSP refinement if enabled
    if config["tsp"]:
        print("Apply TSP refinement...")
        # Use custom TSP optimization like in the original notebook
        from ortools.constraint_solver import pywrapcp, routing_enums_pb2
        
        def custom_tsp_refinement(ids: List[int], data, start_order: List[int] = None) -> List[int]:
            """
            Решает задачу коммивояжера с OR-Tools, используя GUIDED_LOCAL_SEARCH.
            
            ids: список ID точек (без депо)
            data: объект с методом safe_dist(i, j)
            start_order: optional, список ID в желаемом порядке для стартового решения
            """
            def route_cost(route_ids: List[int]) -> int:
                cost = 0
                prev = 0  # depot
                for node in route_ids:
                    cost += data.safe_dist(prev, node)
                    prev = node
                cost += data.safe_dist(prev, 0)  # возврат в depot
                return cost
            best_route = ids
            best_cost = route_cost(best_route)
            if not ids:
                return []

            # Создаём node_ids: 0 = depot, потом остальные
            node_ids = [0] + ids
            n = len(node_ids)

            # Матрица расстояний
            distance_matrix = [
                [data.safe_dist(node_ids[i], node_ids[j]) for j in range(n)]
                for i in range(n)
            ]

            # Routing
            manager = pywrapcp.RoutingIndexManager(n, 1, 0)
            routing = pywrapcp.RoutingModel(manager)

            def distance_callback(from_index, to_index):
                return distance_matrix[manager.IndexToNode(from_index)][manager.IndexToNode(to_index)]

            transit_callback_index = routing.RegisterTransitCallback(distance_callback)
            routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

            # Параметры поиска
            search_parameters = pywrapcp.DefaultRoutingSearchParameters()
            search_parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
            search_parameters.time_limit.seconds = 5
            search_parameters.log_search = False  # можно True для дебага
            search_parameters.use_full_propagation = False

            # Если start_order задан, создаём Assignment из него
            if start_order is not None:
                # Преобразуем реальные ID в внутренние индексы RoutingIndexManager
                id_to_index = {nid: idx for idx, nid in enumerate(node_ids)}
                route_indices = [id_to_index[nid] for nid in start_order if nid in id_to_index]
                # Добавляем депо в начало, если его нет
                if route_indices[0] != 0:
                    route_indices = [0] + route_indices
                initial_assignment = routing.ReadAssignmentFromRoutes([route_indices], True)
                solution = routing.SolveFromAssignmentWithParameters(initial_assignment, search_parameters)
            else:
                # Пусть OR-Tools строит стартовое решение сама
                solution = routing.SolveWithParameters(search_parameters)

            if solution is None:
                raise RuntimeError("No solution found")

            # Извлекаем маршрут
            route = []
            index = routing.Start(0)
            while not routing.IsEnd(index):
                route.append(node_ids[manager.IndexToNode(index)])
                index = solution.Value(routing.NextVar(index))

            new_route = route[1:]  # убираем depot из возвращаемого маршрута

            # Сравниваем стоимость
            if route_cost(new_route) <= best_cost:
                return new_route
            else:
                return best_route
        
        # Apply TSP optimization to each route
        full_routes = []
        for cid, route in tqdm.tqdm(routes.items(), desc="TSP optimization"):
            r = []
            for i in route.seq:
                r.extend(i.seq)
            if len(r) > 0:
                new_r = custom_tsp_refinement(r, data)
                full_routes.append(
                    {"courier_id": cid, "route": [WAREHOUSE_ID] + new_r + [WAREHOUSE_ID]}
                )
        solution = {"routes": full_routes}
    
    # Save final solution
    Path(args.output).write_text(json.dumps(solution, indent=2), encoding="utf-8")
    print(f"Solution saved to {args.output}")
    
    # Print statistics
    print(f"Total routes: {len(solution['routes'])}")
    print(f"Total couriers used: {len(set(accepted_couriers))}")
    
    conn.close()


if __name__ == "__main__":
    main()
