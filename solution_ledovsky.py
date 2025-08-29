# python solution_ledovsky.py --orders ml_ozon_logistic_dataSetOrders.json --couriers ml_ozon_logistic_dataSetCouriers.json --durations_json ml_ozon_logistic_dataDurations.json --durations_db durations.sqlite --output solution.json

import argparse
import json
from pathlib import Path
from collections import defaultdict
from ledovsky.tsp import ortools_tsp, nn_sequence, refine_solution_tsp
from ledovsky.data import Data, ram_mb
from ledovsky.models import Pack, Route, Packs
from ledovsky.insert import insertion
from ledovsky.alns import apply_alns


WAREHOUSE_ID = 0
MAX_WORK_TIME = 12 * 3600
PENALTY = 3000
DEFAULT_SERVICE_TIME = 300


def build_packs(data: Data) -> tuple[list[Pack], int, int]:
    print("Build packs")
    mp_orders = defaultdict(list)
    for oid, o in data.orders.items():
        if oid == 0:
            continue
        mp_orders[o["MpId"]].append(oid)

    packs = []
    inter_dist_total_before = 0
    inter_dist_total = 0
    for idx, (mpid, ids) in enumerate(mp_orders.items()):
        seq = nn_sequence(ids, data)
        inter_dist_total_before += data.seq_dist(seq)
        seq = ortools_tsp([0] + seq, data, keep_last=False)[1:]
        inter_dist = data.seq_dist(seq)
        inter_dist_total += data.seq_dist(seq)
        dist_to_from = data.safe_dist(WAREHOUSE_ID, seq[0]) + data.safe_dist(seq[-1], WAREHOUSE_ID)
        packs.append(Pack(idx, mpid, seq, inter_dist, dist_to_from, data.mp_stats))
    return Packs.build(packs, data, {}), inter_dist_total, inter_dist_total_before


def print_routes_stats(routes: dict[int, Route], unassigned: list[Pack]):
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


def routes_to_output(routes: dict[int, Route]) -> dict:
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", required=True)
    parser.add_argument("--couriers", required=True)
    parser.add_argument("--durations_json", required=True)
    parser.add_argument("--durations_db", required=True)
    parser.add_argument("--build_rows", type=int, default=0)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    data = Data(
        args.orders,
        args.couriers,
        args.durations_json,
        args.durations_db,
        args.build_rows,
    )
    packs, _, _ = build_packs(data)
    routes, unassigned = insertion(packs, data)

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
    routes, unassigned = apply_alns(packs, routes, data, unassigned, config=config)
    print_routes_stats(routes, unassigned)
    solution = routes_to_output(routes)

    if config["tsp"]:
        print("Apply TSP")
        solution = refine_solution_tsp(solution, data)

    Path(args.output).write_text(json.dumps(solution, indent=2), encoding="utf-8")
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
