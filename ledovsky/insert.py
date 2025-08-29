from tqdm import tqdm
from typing import Optional
import numpy.random as rnd

from .data import Data
from .models import Pack, Route, Packs
from .const import WAREHOUSE_ID, MAX_WORK_TIME, PENALTY


def find_optimal_insertion(
    seq: list[Pack],
    pack: Pack,
    data: Data,
    blink_rate: int = 0,
    rng: Optional[rnd.Generator] = None,
) -> tuple[int, int]:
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
        blink = False
        if rng is not None and rng.random() < blink_rate:
            blink = True
        prev_last = WAREHOUSE_ID if idx == 0 else seq[idx - 1].last()
        next_first = WAREHOUSE_ID if idx == n else seq[idx].first()
        add = (
            data.safe_dist(prev_last, pack.first())
            + data.safe_dist(pack.last(), next_first)
            - data.safe_dist(prev_last, next_first)
            + pack.inter_dist
        )
        if best_add is None or (add < best_add and not blink):
            best_add = add
            best_idx = idx
    
    return best_idx, best_add


def insertion_step(
    routes: dict[int, Route],
    pack: Pack,
    data: Data,
    blink_rate: int = 0,
    rng: Optional[rnd.Generator] = None,
) -> tuple[Optional[dict[int, Route]], Optional[int]]:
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
        idx, add = find_optimal_insertion(route.seq, pack, data, blink_rate, rng)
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
        return None, None
    route = routes[best_cid]
    route.seq = route.seq[:best_idx] + [pack] + route.seq[best_idx:]
    route.total_time += best_cost
    route.inter_dist += pack.inter_dist
    route.service_time += best_st
    route.intra_dist = route.total_time - route.inter_dist - route.service_time
    return routes, best_cid


def insertion(packs: Packs, data: Data) -> tuple[dict[int, Route], list[Pack]]:
    """
    Insert packs into couriers' routes.
    """
    # Step 1: define the order of packs
    # Other options work not so good
    # sorted_packs = sorted(packs, key=lambda p: (p.size * p.max_mp + p.inter_dist + p.dist_to_from), reverse=True)
    # sorted_packs = sorted(packs, key=lambda p: (p.inter_dist + p.dist_to_from), reverse=True)
    sorted_packs = sorted(
        packs.packs_list, key=lambda p: (p.dist_to_from), reverse=True
    )

    # Step 2: assign packs to couriers
    routes: dict[int, Route] = {c["ID"]: Route([], 0) for c in data.couriers}
    unassigned: list[Pack] = []
    for pack in tqdm(sorted_packs, desc="Insertion", unit="pack"):
        res, _ = insertion_step(routes, pack, data)
        if res is None:
            unassigned.append(pack)
        else:
            routes = res
    return routes, unassigned
