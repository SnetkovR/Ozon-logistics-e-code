"""
TSP refinement script.
Example usage:
PYTHONPATH=. python bin/tsp_refine.py --order_distances data/processed/order_distances.bin --orders data/test/ml_ozon_logistic_dataSetOrders.json --order_id_map data/processed/order_id_map.txt --couriers data/test/ml_ozon_logistic_dataSetCouriers.json --input solution.json --output refined.json
"""

import argparse
import json
from pathlib import Path

from tqdm import tqdm

from src.data import Data
from src.tsp import custom_tsp_refinement
from src.utils import print_routes_stats


def main():
    parser = argparse.ArgumentParser(
        description="Apply TSP refinement to existing solution"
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
    parser.add_argument("--input", required=True, help="Path to input solution JSON")
    parser.add_argument(
        "--output", required=True, help="Path to output refined solution JSON"
    )
    args = parser.parse_args()

    # Initialize data accessor
    data = Data(args.orders, args.couriers, args.order_distances, args.order_id_map)

    # Load existing solution
    solution = json.loads(Path(args.input).read_text(encoding="utf-8"))
    routes = solution.get("routes", [])

    # Metrics before refinement
    orig_map = {entry.get("courier_id"): entry.get("route", []) for entry in routes}
    print("Before refinement stats:")
    print_routes_stats(orig_map, data.get_distance, data.get_service_time_by_order)

    refined_routes = []
    for entry in tqdm(routes, desc="TSP on routes", total=len(routes)):
        cid = entry.get("courier_id")
        route = entry.get("route", [])
        # Remove depot if present at ends
        inner = route[1:-1] if len(route) >= 2 else []
        if inner:
            new_inner = custom_tsp_refinement(inner, data.get_distance)
            refined = [0] + new_inner + [0]
        else:
            refined = route
        refined_routes.append({"courier_id": cid, "route": refined})

    # Metrics after refinement
    ref_map = {entry["courier_id"]: entry["route"] for entry in refined_routes}
    print("After refinement stats:")
    print_routes_stats(ref_map, data.get_distance, data.get_service_time_by_order)

    # Save refined solution
    Path(args.output).write_text(
        json.dumps({"routes": refined_routes}, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
