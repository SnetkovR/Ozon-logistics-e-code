"""
Print statistics for a solution JSON using the existing utilities.

Example usage:

PYTHONPATH=. python bin/print_results.py --order_distances data/processed/order_distances.bin --order_id_map data/processed/order_id_map.txt --orders data/test/ml_ozon_logistic_dataSetOrders.json --couriers data/test/ml_ozon_logistic_dataSetCouriers.json --input solution.json

"""

import argparse
import json
from pathlib import Path

from src.data import Data
from src.utils import print_routes_stats


def main():
    parser = argparse.ArgumentParser(description="Print stats for solution JSON")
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
    parser.add_argument("--input", required=True, help="Path to solution JSON")
    args = parser.parse_args()

    data = Data(args.orders, args.couriers, args.order_distances, args.order_id_map)

    solution = json.loads(Path(args.input).read_text(encoding="utf-8"))
    routes_list = solution.get("routes", [])
    routes_map = {entry["courier_id"]: entry["route"] for entry in routes_list}

    print_routes_stats(routes_map, data.get_distance, data.get_service_time_by_order)


if __name__ == "__main__":
    main()
