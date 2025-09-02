import json
import time
from typing import Dict, List
from collections import defaultdict, Counter

import numpy as np
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from ortools.linear_solver import pywraplp

from src.data import Data, WAREHOUSE_ID

def build_cvrp_distance_matrix(data: Data, mpid_to_seq: Dict[int, List[int]]) -> np.ndarray:
    """
    Построить матрицу расстояний для CVRP на основе микрополигонов
    """
    mpids = data.mpids
    ids = [WAREHOUSE_ID] + mpids
    n = len(ids)
    dist_matrix = np.full((n, n), np.inf)
    for i in range(n):
        for j in range(n):
            if i == j:
                dist_matrix[i, j] = 0
            else:
                if i == 0:
                    from_id = WAREHOUSE_ID
                else:
                    from_id = mpid_to_seq[ids[i]][-1]
                if j == 0:
                    to_id = WAREHOUSE_ID
                else:
                    to_id = mpid_to_seq[ids[j]][0]
                dist_matrix[i, j] = data.get_distance(from_id, to_id)
    return dist_matrix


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
    routing.AddDimension(dd_index, 0, int(max_cost), True, "DistanceDemand")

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
        return None, None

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

            arc_dd = arc_distance + (
                int(demands[t]) if (include_demand_at_depot or t != depot) else 0
            )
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


def save_routes_to_json_optimized_single_assignment(
    route_dists,
    orders_data,
    data: Data,
    accepted_couriers=None,
):
    """
    Assign couriers to routes considering individual ServiceTime.
    Each courier can get only one route.
    """
    route_dists_new = []
    final_solutions = [r[1] for r in route_dists]

    couriers = data.couriers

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
        route_mpids = set(
            id_to_mpid.get(oid, 0) for oid in route_ids if id_to_mpid.get(oid, 0) != 0
        )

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

        route_distance = data.seq_dist(route_ids)
        if total_time + route_distance >= 43200:
            print(cid)
            print(total_time, route_distance)
            print(total_time + route_distance)

        route_dists_new.append((total_time + route_distance, route_ids, cid))

    return sorted(route_dists_new)[::-1]


def build_baseline_routes(
    dist_matrix,
    filename="routes_first_step.json",
    timelimit=20,
    data: Data = None,
    mpid_to_inter_dist=None,
    mpid_to_seq=None,
    allowed_courier_ids: List[int] = None,
):
    """Build baseline routes using CVRP"""

    np.fill_diagonal(dist_matrix, 0)

    mpid_counts = Counter(data.order_to_mpid.values())
    courier_ids = (
        allowed_courier_ids
        if allowed_courier_ids is not None
        else data.courier_ids
    )

    mpid_services = defaultdict(list)
    for mpid, courier_map in data.service_times.items():
        for cid, st in courier_map.items():
            if cid not in courier_ids:
                continue
            mpid_services[mpid].append((st, cid))

    stupid_mpid = 0
    optimal_couriers = defaultdict(list)
    c = 0
    for mpid, services in mpid_services.items():
        # sort list [(st, cid), ..] by st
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
    for cid, _mpids in optimal_couriers.items():
        for mpid in _mpids:
            inverted.setdefault(mpid, []).append(cid)

    mpid_to_idx = {}
    for i, m in enumerate(data.mpids):
        mpid_to_idx[m] = i

    fixed = defaultdict(list)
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
                fixed[mpid_to_idx[m] + 1].append(courier_to_idx[cid])

    demand = [0]

    mpid_service_fixed = {}
    for mpid, services in mpid_services.items():
        services_sorted = sorted(services)
        if mpid_to_idx[mpid] + 1 in list(fixed.keys()):
            mpid_service_fixed[mpid] = services_sorted[0][0]
        else:
            mpid_service_fixed[mpid] = services_sorted[-1][0]

    for mpid in data.mpids:
        tsp_len = mpid_to_inter_dist[mpid]
        service_time = mpid_service_fixed.get(mpid, 300)
        total_service_time = service_time * mpid_counts[mpid]
        demand.append(tsp_len + total_service_time)

    demand = np.array(demand)
    total_distance, routes = solve_cvrp_distance_plus_demand(
        dist_matrix.astype(int).tolist(),
        list(demand),
        280,
        43200,
        time_limit_sec=timelimit,
        fixed_assignments=fixed,
    )

    final_solutions = []

    mpid_to_ids = defaultdict(list)
    id_to_mpid = {}

    for o in data.orders.values():
        mpid = o["MpId"]
        oid = o["ID"]
        mpid_to_ids[mpid].append(oid)
        id_to_mpid[oid] = mpid

    for ID in range(len(routes)):
        route = list(routes[ID])
        ids_in_route = []
        for rid in route:
            mpid = data.mpids[rid - 1]
            ids_in_route.extend(mpid_to_seq[mpid])
        final_solutions.append([0] + ids_in_route + [0])

    accepted_couriers = []
    accepted_routes = []
    accepted_routes_dirty = [final_solutions[i] for i in range(len(good_cids))]

    for i, r in enumerate(accepted_routes_dirty):
        if r[1] != 0:
            accepted_routes.append(r)
            accepted_couriers.append(good_cids[i])

    route_dists = [
        (data.seq_dist(route), route) for route in final_solutions[len(good_cids) :]
    ]
    route_dists = [r for r in route_dists if r[1][1] != 0]
    route_dists = sorted(route_dists)[::-1]

    route_dists_new = save_routes_to_json_optimized_single_assignment(
        route_dists, data.orders, data, accepted_couriers
    )

    for _, route, cid in route_dists_new:
        accepted_routes.append(route)
        accepted_couriers.append(cid)

    routes_assignment = []
    routes = {}
    for cid, route_ids in zip(accepted_couriers, accepted_routes):
        routes_assignment.append({"courier_id": cid, "route": route_ids})
        routes[cid] = route_ids

    with open(filename, "w", encoding="utf-8") as f:
        json.dump({"routes": routes_assignment}, f, ensure_ascii=False, indent=2)

    return routes


def optimize_courier_assignment(final_solutions, orders_data, couriers):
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

    num_couriers = len(couriers)
    num_routes = len(final_solutions)

    cost_matrix = np.zeros((num_couriers, num_routes))

    for i, courier in enumerate(couriers):
        for j, route_ids in enumerate(final_solutions):
            route_mpids = set(
                id_to_mpid.get(oid, 0)
                for oid in route_ids
                if id_to_mpid.get(oid, 0) != 0
            )
            cost_matrix[i][j] = courier_total_time_for_route(
                courier, route_mpids, mpid_counts
            )

    solver = pywraplp.Solver.CreateSolver("SCIP")

    x = {}
    for i in range(num_couriers):
        for j in range(num_routes):
            x[i, j] = solver.IntVar(0, 1, f"x[{i},{j}]")

    for j in range(num_routes):
        solver.Add(
            sum(x[i, j] for i in range(num_couriers)) == 1, f"must_assign_route_{j}"
        )

    for i in range(num_couriers):
        solver.Add(sum(x[i, j] for j in range(num_routes)) <= 1, f"courier_{i}_limit")

    solver.Minimize(
        solver.Sum(
            x[i, j] * cost_matrix[i][j]
            for i in range(num_couriers)
            for j in range(num_routes)
        )
    )

    status = solver.Solve()

    routes_assignment = []
    assigned_couriers = set()

    if status == pywraplp.Solver.OPTIMAL:
        for j in range(num_routes):
            for i in range(num_couriers):
                if x[i, j].solution_value() > 0.5:
                    routes_assignment.append(
                        {"courier_id": couriers[i]["ID"], "route": final_solutions[j]}
                    )
                    assigned_couriers.add(couriers[i]["ID"])
                    break
            else:
                routes_assignment.append(
                    {"courier_id": None, "route": final_solutions[j]}
                )

    return routes_assignment
