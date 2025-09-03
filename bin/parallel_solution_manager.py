#!/usr/bin/env python3
"""
Script to manage parallel solver solutions.
Combines functionality for selecting the best solution and displaying statistics.
Uses total time (travel + service + penalty) to compare solutions.
"""

import os
import json
import shutil
import argparse
from pathlib import Path

from src.data import Data
from src.utils import calculate_routes_stats 


def main():
    parser = argparse.ArgumentParser(description="Manage parallel solver solutions")
    parser.add_argument("--parallel-dir", required=True, help="Directory containing parallel solution files")
    parser.add_argument("--final-solution", required=True, help="Path to final solution file")
    parser.add_argument("--orders", required=True, help="Path to orders JSON file")
    parser.add_argument("--couriers", required=True, help="Path to couriers JSON file")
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
    
    args = parser.parse_args()
    
    data = Data(args.orders, args.couriers, args.order_distances, args.order_id_map)

    print("\nРезультаты всех параллельных запусков:")
    print("=" * 50)
    
    best_total_time = float('inf')
    best_file = None
    for i in range(1, 5):
        routes_file = os.path.join(args.parallel_dir, f"optimized_solution_{i}.json")
        if os.path.exists(routes_file):
            with open(routes_file, 'r') as f:
                solution = json.load(f)
            routes_list = solution.get("routes", [])
            routes_map = {entry["courier_id"]: entry["route"] for entry in routes_list}

            total_time = calculate_routes_stats(routes_map, data.get_distance, data.get_service_time_by_order).get('total_time', None)
            if total_time != float('inf'):
                print(f"Вариант {i}: total time = {total_time}")
                if total_time < best_total_time:
                    best_total_time = total_time
                    best_file = routes_file
            else:
                print(f"Вариант {i}: ошибка вычисления total time")
        else:
            print(f"Вариант {i}: Файл не найден")
    
    print("=" * 50)
    if best_file:
        print(f"Выбранный лучший вариант: {os.path.basename(best_file)} с total time = {best_total_time}s")
    
    shutil.copy(best_file, args.final_solution)
    print(f"Финальное решение скопировано в {args.final_solution}")


if __name__ == "__main__":
    main()
