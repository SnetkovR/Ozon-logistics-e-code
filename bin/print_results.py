"""
Print statistics for a solution JSON using the existing utilities.

Example usage:

PYTHONPATH=. python bin/print_results.py --order_distances data/processed/order_distances.bin --order_id_map data/processed/order_id_map.txt --orders data/test/ml_ozon_logistic_dataSetOrders.json --couriers data/test/ml_ozon_logistic_dataSetCouriers.json --input solution.json

"""
import argparse
import json
from pathlib import Path
from src.utils import read_service_times, print_routes_stats
from src.data import Data

def main():
    parser = argparse.ArgumentParser(description="Print stats for solution JSON")
    parser.add_argument("--input", required=True, help="Path to solution JSON")
    parser.add_argument("--couriers", required=True, help="Path to couriers JSON")
    parser.add_argument("--orders", required=True, help="Path to orders JSON")
    parser.add_argument("--order_distances", required=True, help="Path to order distances binary matrix")
    parser.add_argument("--order_id_map", help="Path to order ID map text file")
    args = parser.parse_args()


    data = Data(
        args.orders,
        args.couriers,
        args.order_distances,
        args.order_id_map
    )

    solution = json.loads(Path(args.input).read_text(encoding="utf-8"))
    routes_list = solution.get("routes", [])
    routes_map = {entry["courier_id"]: entry["route"] for entry in routes_list}

    print_routes_stats(routes_map, data.get_distance, data.get_service_time_by_order)

if __name__ == "__main__":
    main()
