# python ledovsky.py --orders ml_ozon_logistic_dataSetOrders.json --couriers ml_ozon_logistic_dataSetCouriers.json --durations_json ml_ozon_logistic_dataDurations.json --durations_db durations.sqlite --output solution.json

from data import Data, ram_mb
import argparse
import json
from pathlib import Path
from collections import defaultdict
from tqdm import tqdm


WAREHOUSE_ID = 0
MAX_WORK_TIME = 12 * 3600
PENALTY = 3000
DEFAULT_SERVICE_TIME = 300


class Pack:
    def __init__(self, id, mpid, seq, inter_dist, dist_to_from, mp_stats):
        self.id = id
        self.mpid = mpid
        self.seq = seq
        self.size = len(seq)
        self.inter_dist = inter_dist
        stats = mp_stats.get(mpid)
        self.min_mp = stats["min_mp"]
        self.max_mp = stats["max_mp"]
        self.mean_mp = stats["mean_mp"]
        self.dist_to_from = dist_to_from

    def first(self):
        return self.seq[0]

    def last(self):
        return self.seq[-1]


class Route:
    def __init__(
        self,
        seq: list[Pack],
        total_time: int = 0,
        intra_dist: int = 0,
        inter_dist: int = 0,
        service_time: int = 0,
    ):
        self.seq = seq
        self.total_time = total_time
        self.intra_dist = intra_dist
        self.inter_dist = inter_dist
        self.service_time = service_time


def nn_sequence(ids, data: Data):
    if not ids:
        return []
    start = min(ids, key=lambda x: data.safe_dist(WAREHOUSE_ID, x))
    seq = [start]
    remaining = set(ids)
    remaining.remove(start)
    cur_id = start
    while remaining:
        nxt = min(remaining, key=lambda x: data.safe_dist(cur_id, x))
        seq.append(nxt)
        remaining.remove(nxt)
        cur_id = nxt
    return seq


def build_packs(data: Data) -> list[Pack]:
    print("Build packs")
    mp_orders = defaultdict(list)
    for oid, o in data.orders.items():
        if oid == 0:
            continue
        mp_orders[o["MpId"]].append(oid)

    packs = []
    for idx, (mpid, ids) in enumerate(mp_orders.items()):
        seq = nn_sequence(ids, data)
        inter_dist = sum(data.safe_dist(a, b) for a, b in zip(seq[:-1], seq[1:]))
        dist_to_from = data.safe_dist(WAREHOUSE_ID, seq[0]) + data.safe_dist(seq[-1], WAREHOUSE_ID)
        packs.append(Pack(idx, mpid, seq, inter_dist, dist_to_from, data.mp_stats))
    return packs


def find_optimal_insertion(seq: list[Pack], pack: Pack, data: Data) -> tuple[int, int]:
    """
    Calculate the optimal position to insert a Pack into an existing sequence of Packs.

    Parameters:
        seq (list[Pack]): Current sequence of packs.
        pack (Pack): The pack to insert.
        data (Data): Data object providing safe_dist method.

    Returns:
        tuple[int, int]: (insertion index, additional travel cost).
    """
    best_idx = 0
    best_add = None
    n = len(seq)
    for idx in range(n + 1):
        prev_last = WAREHOUSE_ID if idx == 0 else seq[idx - 1].last()
        next_first = WAREHOUSE_ID if idx == n else seq[idx].first()
        add = (
            data.safe_dist(prev_last, pack.first())
            + data.safe_dist(pack.last(), next_first)
            - data.safe_dist(prev_last, next_first)
            + pack.inter_dist
        )
        if best_add is None or add < best_add:
            best_add = add
            best_idx = idx
    return best_idx, best_add


def insertion_step(
    routes: dict[int, Route], pack: Pack, data: Data
) -> dict[int, Route] | None:
    """
    Determine the best courier to insert a Pack based on minimal combined cost (travel + service time),
    and update the routes by inserting the pack if a courier can accommodate it within MAX_WORK_TIME.

    Parameters:
        routes (dict[int, Route]): Mapping from courier ID to their current Route.
        pack (Pack): The pack to insert.
        data (Data): Data object providing safe_dist and get_service_time methods.

    Returns:
        dict[int, Route] | None: Updated routes with the pack inserted into the best courier's Route,
            or None if no courier can fit the pack without exceeding MAX_WORK_TIME.
    """
    best_cid = None
    best_cost = None
    best_st = None
    best_idx = None
    for cid, route in routes.items():
        idx, add = find_optimal_insertion(route.seq, pack, data)
        st = pack.size * data.get_service_time(cid, pack.mpid)
        total = add + st
        if route.total_time + total > MAX_WORK_TIME:
            continue
        if total >= PENALTY * pack.size:
            continue
        if best_cost is None or total < best_cost:
            best_cost = total
            best_st = st
            best_cid = cid
            best_idx = idx
    if best_cid is None:
        return None
    route = routes[best_cid]
    route.seq = route.seq[:best_idx] + [pack] + route.seq[best_idx:]
    route.total_time += best_cost
    route.inter_dist += pack.inter_dist
    route.service_time += best_st
    route.intra_dist = route.total_time - route.inter_dist - route.service_time
    return routes


def insertion(packs: list[Pack], data: Data) -> tuple[dict[int, Route], list[Pack]]:

    # Step 1: define the order of packs
    # Other options work not so good
    # sorted_packs = sorted(packs, key=lambda p: (p.size * p.max_mp + p.inter_dist + p.dist_to_from), reverse=True)
    # sorted_packs = sorted(packs, key=lambda p: (p.inter_dist + p.dist_to_from), reverse=True)
    sorted_packs = sorted(packs, key=lambda p: (p.dist_to_from), reverse=True)

    # Step 2: assign packs to couriers
    routes: dict[int, Route] = {c["ID"]: Route([], 0) for c in data.couriers}
    unassigned: list[Pack] = []
    for pack in tqdm(sorted_packs, desc="Insertion", unit="pack"):
        res = insertion_step(routes, pack, data)
        if res is None:
            unassigned.append(pack)
        else:
            routes = res
    return routes, unassigned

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
    packs = build_packs(data)
    routes, unassigned = insertion(packs, data)
    print_routes_stats(routes, unassigned)
    output = routes_to_output(routes)
    Path(args.output).write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
