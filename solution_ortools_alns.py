#!/usr/bin/env python3
"""
Solution using OR-Tools CVRP + TSP refinement (ALNS optimization moved to C++ solver)
Based on the Jupyter notebook or_tools+alns.ipynb

Usage:
python solution_ortools_alns.py --orders data/test/ml_ozon_logistic_dataSetOrders.json --couriers data/test/ml_ozon_logistic_dataSetCouriers.json --durations_json data/test/ml_ozon_logistic_dataDurations.json --durations_db data/test/ml_ozon_logistic_dataDurations.db --output solution_cvrp.json
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

# ALNS removed - will be done by C++ solver
from src.data import Data
from src.ortools_cvrp import build_cvrp_distance_matrix, build_baseline_routes, optimize_courier_assignment
from src.tsp import basic_tsp
from src.utils import print_routes_stats

WAREHOUSE_ID = 0
MAX_WORK_TIME = 13 * 3600
PENALTY = 3000
DEFAULT_SERVICE_TIME = 300


def main():
    parser = argparse.ArgumentParser(
        description="OR-Tools + ALNS solution for logistics optimization"
    )
    parser.add_argument(
        "--orders",
        help="Path to orders JSON file",
        default="data/test/ml_ozon_logistic_dataSetOrders.json",
    )
    parser.add_argument(
        "--couriers",
        help="Path to couriers JSON file",
        default="data/test/ml_ozon_logistic_dataSetCouriers.json",
    )
    parser.add_argument(
        "--order_distances",
        default="data/processed/order_distances.bin",
        help="Path to binary order distance matrix",
    )
    parser.add_argument(
        "--order_id_map",
        default="data/processed/order_id_map.txt",
        help="Path to order ID map file",
    )
    parser.add_argument("--output", required=True, help="Output solution file path")

    args = parser.parse_args()

    print("Loading data...")

    data = Data(args.orders, args.couriers, args.order_distances, args.order_id_map)

    print("Building micro-polygon packs...")

    mpid_to_inter_dist = {}
    mpid_to_seq = {}

    routes = {}
    for mpid, ids in data.mpid_to_orders.items():
        seq = basic_tsp([0] + ids, data)[1:]
        inter_dist = data.seq_dist(seq)
        routes[mpid] = seq

        mpid_to_inter_dist[mpid] = inter_dist
        mpid_to_seq[mpid] = seq

    print("Building distance matrix...")

    # Build distance matrix for CVRP using standalone helper
    dist_matrix = build_cvrp_distance_matrix(data, mpid_to_seq)

    print(f"Distance matrix shape: {dist_matrix.shape}")

    print("Couriers before step 1:", len(data.courier_ids))

    print("Step 1: CVRP Baseline")
    routes = build_baseline_routes(
        dist_matrix,
        filename="routes_first_step.json",
        timelimit=60,
        # timelimit=20,
        data=data,
        mpid_to_inter_dist=mpid_to_inter_dist,
        mpid_to_seq=mpid_to_seq,
        allowed_courier_ids=data.courier_ids,
    )

    print("Couriers before step 2:", len(routes.keys()))

    print("Step 2: CVRP with reduced courier set")
    routes = build_baseline_routes(
        dist_matrix,
        filename="routes_second_step.json",
        timelimit=180,
        # timelimit=20,
        data=data,
        mpid_to_inter_dist=mpid_to_inter_dist,
        mpid_to_seq=mpid_to_seq,
        allowed_courier_ids=routes.keys(),
    )

    print_routes_stats(routes, data.get_distance, data.get_service_time_by_order, list(data.orders.keys()))

    # Step 3: Optimize courier assignment
    print("Step 3: Optimizing courier assignment...")
    routes_assignment = optimize_courier_assignment(list(routes.values()), data.orders, data.couriers)

    with open("routes_third_step.json", "w", encoding="utf-8") as f:
        json.dump({"routes": routes_assignment}, f, ensure_ascii=False, indent=2)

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

    solution = {}
    solution["routes"] = []
    routes = {}
    for cid, r in zip(accepted_couriers, accepted_routes):
        route = {"courier_id": cid, "route": r}
        solution["routes"].append(route)
        routes[cid] = r

    print_routes_stats(routes, data.get_distance, data.get_service_time_by_order, list(data.orders.keys()))

    # Save final solution
    Path(args.output).write_text(json.dumps(solution, indent=2), encoding="utf-8")
    print(f"Solution saved to {args.output}")

    # Print statistics
    print(f"Total routes: {len(solution['routes'])}")
    print(f"Total couriers used: {len(set(accepted_couriers))}")


if __name__ == "__main__":
    main()
