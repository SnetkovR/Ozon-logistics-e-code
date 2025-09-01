#!/usr/bin/env python3
"""
Compare distances from OptimizedDistanceManager (solution_ortools_alns.py)
and Data.safe_dist (ledovsky/data.py) over a sample of edges from SQLite.

Usage example (paths from repo data/):
  python compare_distance_managers.py \
    --orders data/ml_ozon_logistic_dataSetOrders.json \
    --couriers data/ml_ozon_logistic_dataSetCouriers.json \
    --db data/durations.sqlite \
    --durations-json data/ml_ozon_logistic_dataDurations.json \
    --order-dist-bin data/processed/order_distances.bin \
    --order-id-map data/processed/order_id_map.txt \
    --sample 5000

This script compares a random sample of pairs. It generates `--sample`
random (from_id, to_id) pairs from the set {0 (warehouse)} ∪ Orders.

Notes:
- The durations DB must contain table `dists(f INTEGER, t INTEGER, d INTEGER)`.
- The order distance binary and ID map must correspond to the same IDs as in the DB.
"""

import argparse
import sqlite3
import sys
from pathlib import Path
import random
from typing import Optional
from tqdm import tqdm

from ledovsky.data import Data
from solution_ortools_alns import OptimizedDistanceManager


def choices(population, k):
    """Python 3.9 compatible random.choices wrapper without weights."""
    return [population[random.randrange(0, len(population))] for _ in range(k)]


def main():
    p = argparse.ArgumentParser(description="Compare distance implementations")
    p.add_argument("--orders", required=True, help="Path to orders JSON")
    p.add_argument("--couriers", required=True, help="Path to couriers JSON")
    p.add_argument("--durations-json", required=False, default="unused.json",
                   help="Path to durations JSON (only used if DB needs building)")
    p.add_argument("--db", required=True, help="Path to durations SQLite DB")
    p.add_argument("--order-dist-bin", required=True, help="Path to order distance binary matrix")
    p.add_argument("--order-id-map", required=True, help="Path to order ID → index map (newline-separated IDs)")
    p.add_argument("--sample", type=int, required=True, help="How many random (from,to) pairs to compare")
    args = p.parse_args()

    # Validate input paths early
    for k in ("orders", "couriers", "db", "order_dist_bin", "order_id_map"):
        path = getattr(args, k)
        if not Path(path).exists():
            print(f"Error: {k} not found at {path}", file=sys.stderr)
            return 2

    # Set up Data (uses SQLite). If DB exists, durations_json won't be touched.
    data = Data(
        orders_json_path=args.orders,
        couriers_json_path=args.couriers,
        durations_json_path=args.durations_json,
        db_path=args.db,
        build_rows=0,
    )

    # Set up OptimizedDistanceManager (uses binary matrices)
    odm = OptimizedDistanceManager(
        order_distances_path=args.order_dist_bin,
        mp_distances_path=None,
        order_id_map_path=args.order_id_map,
    )


    # Build population of IDs: warehouse (0) + all order IDs
    id_population = [0] + sorted(int(x) for x in data.orders.keys())
    n = args.sample
    progress = tqdm(range(n), total=n, unit="pair", desc="Comparing (random)")
    checked = 0
    for _ in progress:
        a, b = random.choice(id_population), random.choice(id_population)
        v1 = data.safe_dist(a, b)
        v2 = odm.get_distance_between_orders(a, b)
        checked += 1
        if v1 != v2:
            progress.close()
            print(f"First mismatch after {checked} comparisons:")
            print(f"  order_from={a}, order_to={b}")
            print(f"  Data.safe_dist = {v1}")
            print(f"  ODM.get_distance_between_orders = {v2}")
            print(f"  diff = {abs(v1 - v2)}")
            return 1

    progress.close()
    print(f"All good! Compared {checked} pairs, all equal.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
