import copy
import random

import numpy as np
import numpy.random as rnd
from alns import ALNS
from alns.accept import HillClimbing
from alns.select import RandomSelect
from alns.stop import MaxIterations
from tqdm import tqdm

from .const import WAREHOUSE_ID
from .data import Data
from .insert import insertion_step
from .models import Pack, Packs, Route




class CvrpState:
    """
    Solution state for CVRP. It has two data members, routes and unassigned.
    Routes is a list of list of integers, where each inner list corresponds to
    a single route denoting the sequence of customers to be visited. A route
    does not contain the start and end depot. Unassigned is a list of integers,
    each integer representing an unassigned customer.
    """

    def __init__(
        self,
        routes: dict[int, Route],
        data: Data,
        packs: Packs,
        unassigned: list[Pack] = None,
        config: dict = None,
    ):
        self.routes = routes
        self.cids = list(self.routes.keys())
        self.data = data
        self.packs = packs
        self.unassigned = unassigned if unassigned is not None else []
        self.config = config

    def copy(self):
        return CvrpState(
            copy.deepcopy(self.routes),
            self.data,
            self.packs.copy(),
            self.unassigned.copy(),
            self.config,
        )

    def objective(self):
        """
        Computes the total route costs.
        """
        return sum(route.total_time for route in self.routes.values())

    @property
    def cost(self):
        """
        Alias for objective method. Used for plotting.
        """
        return self.objective()


def random_removal(state: CvrpState, rng: rnd.Generator):
    state = state.copy()

    cids = [cid for cid, route in state.routes.items() if len(route.seq) > 0]
    cid = rng.choice(cids)
    route = state.routes[cid]
    pack_idx = rng.integers(0, len(route.seq))

    pack = route.seq[pack_idx]
    route.inter_dist -= pack.inter_dist
    route.service_time -= pack.service_time(cid, state.data)

    prev_idx = pack_idx - 1
    prev_pack = route.seq[prev_idx] if prev_idx >= 0 else None
    prev_order_idx = prev_pack.last() if prev_pack is not None else WAREHOUSE_ID

    next_idx = pack_idx + 1
    next_pack = route.seq[next_idx] if next_idx < len(route.seq) else None
    next_order_idx = next_pack.first() if next_pack is not None else WAREHOUSE_ID

    route.intra_dist -= (
        state.data.safe_dist(prev_order_idx, pack.first())
        + state.data.safe_dist(pack.last(), next_order_idx)
        - state.data.safe_dist(prev_order_idx, next_order_idx)
    )
    route.total_time = route.inter_dist + route.intra_dist + route.service_time

    state.packs.unassign_pack(pack.id)
    route.seq.pop(pack_idx)
    state.unassigned.append(pack)

    return state


def best_insertion(state: CvrpState, rng: rnd.Generator):
    inserted = []
    unassigned = sorted(state.unassigned, key=lambda p: (p.dist_to_from), reverse=True)
    for i in range(len(unassigned)):
        pack = unassigned[i]
        routes, cid = insertion_step(state.routes, pack, state.data)
        state.packs.assign_pack(pack.id, cid)
        if routes is not None:
            state.routes = routes
            inserted.append(i)
    state.unassigned = [
        pack for i, pack in enumerate(state.unassigned) if i not in inserted
    ]
    return state


def insertion_w_blinks(state: CvrpState, rng: rnd.Generator):
    inserted = []
    # unassigned = sorted(state.unassigned, key=lambda p: (p.dist_to_from), reverse=True)
    unassigned = sorted(state.unassigned, key=lambda p: (p.dist_to_from), reverse=False)
    # unassigned = state.unassigned
    rng.shuffle(unassigned)
    for i in range(len(unassigned)):
        pack = unassigned[i]
        routes, cid = insertion_step(state.routes, pack, state.data, blink_rate=state.config["gamma"], rng=rng)
        state.packs.assign_pack(pack.id, cid)
        if routes is not None:
            state.routes = routes
            inserted.append(i)
    state.unassigned = [
        pack for i, pack in enumerate(state.unassigned) if i not in inserted
    ]
    return state


def sisr_destruction(state: CvrpState, rng: rnd.Generator):
    """
    String removal: remove substrings from up to k distinct routes based on adjacency.
    """
    state = state.copy()
    l_max = state.config["l_max"]
    avg_n_removed = state.config["avg_n_removed"]
    k_max = 4 * avg_n_removed / (1 + l_max) - 1
    k = int(np.floor(rng.random() * k_max + 1))
    removed = []
    removed_routes = set()

    # select initial random pack that is assigned
    packs_list = state.packs.packs_list
    while True:
        initial_pack = packs_list[rng.integers(0, len(packs_list))]
        initial_cid = state.packs.courier_of_pack(initial_pack.id)
        if initial_cid is not None:
            break
    
    adjacency = state.packs.adj[initial_pack.id]
    for pack_id in adjacency:
        if len(removed_routes) >= k:
            break
        cid_t = state.packs.courier_of_pack(pack_id)
        if cid_t is None or cid_t in removed_routes:
            continue
        route = state.routes[cid_t]
        l_t_max = min(len(route.seq), l_max)
        if l_t_max <= 0:
            continue
        l_t = int(np.floor(rng.random() * l_t_max + 1))

        is_split_string = l_t > 3 and rng.random() < state.config["alpha"]
        if is_split_string:
            # exponential distribution for m
            seq_len = len(state.routes[cid_t].seq)
            max_m = max(0, seq_len - l_t)
            m = 0
            if max_m >= 1:
                m = 1
                while rng.random() <= state.config["beta"] and m < max_m:
                    m += 1
            string_removed = remove_split_string(
                state.routes, cid_t, pack_id, l_t, m, rng
            )
        else:
            string_removed = remove_string(state.routes, cid_t, pack_id, l_t, rng)

        removed.extend(string_removed)
        removed_routes.add(cid_t)
        # update route metrics after removal
        state.routes[cid_t].update_metrics(cid_t, state.data)

    for r in removed:
        state.packs.unassign_pack(r.id)

    state.unassigned.extend(removed)
    rng.shuffle(state.unassigned)
    return state


def remove_string(
    routes: dict[int, Route], cid: int, pack_id: int, length: int, rng: rnd.Generator
) -> list[Pack]:
    """
    In‐place remove and return up to `length` Pack objects from routes[cid].
    The removed slice is randomly chosen so that it includes the first occurrence of pack_id.

    Operates directly on route.seq; returns the list of removed Pack objects.
    Raises KeyError if cid is not a key in routes, or ValueError if pack_id isn’t in route.seq.
    """
    if cid not in routes:
        raise KeyError(f"Courier id {cid} not in routes")
    route = routes[cid]
    idx = next((i for i, pack in enumerate(route.seq) if pack.id == pack_id), None)
    if idx is None:
        raise ValueError(f"Pack id {pack_id} not in route for courier {cid}")
    # choose random start so pack_id is included
    start_min = max(0, idx - length + 1)
    start_max = idx
    start = rng.integers(start_min, start_max + 1)
    end = min(start + length, len(route.seq))
    removed = route.seq[start:end]
    route.seq = route.seq[:start] + route.seq[end:]
    return removed

def remove_split_string(
    routes: dict[int, Route], cid: int, pack_id: int, length: int, m:int, rng: rnd.Generator
) -> list[Pack]:
    """
    Operates as remove_string for length + m. but preserves random m consecutive packs
    """
    if cid not in routes:
        raise KeyError(f"Courier id {cid} not in routes")
    route = routes[cid]
    idx = next((i for i, pack in enumerate(route.seq) if pack.id == pack_id), None)
    if idx is None:
        raise ValueError(f"Pack id {pack_id} not in route for courier {cid}")
    # determine slice bounds for length + m
    total_len = length + m
    start_min = max(0, idx - total_len + 1)
    start_max = idx
    start = rng.integers(start_min, start_max + 1)
    end = min(start + total_len, len(route.seq))
    full_slice = route.seq[start:end]
    if len(full_slice) == 0:
        return []
    # select m consecutive items to preserve
    preserve_count = min(m, len(full_slice))
    start_preserve = rng.integers(0, len(full_slice) - preserve_count + 1)
    preserved_ids = {
        pack.id 
        for pack in full_slice[start_preserve:start_preserve + preserve_count]
    }
    # split preserved and removed
    removed = [pack for pack in full_slice if pack.id not in preserved_ids]
    new_slice = [pack for pack in full_slice if pack.id in preserved_ids]
    # reconstruct sequence
    route.seq = route.seq[:start] + new_slice + route.seq[end:]
    return removed

def apply_alns(
    packs: Packs,
    routes: dict[int, Route],
    data: Data,
    unassigned: list[Pack] | None = None,
    config: dict = None,
) -> tuple[dict[int, Route], list[Pack]]:
    # reinit packs to account set routes
    packs = Packs.build(packs.packs_list, data, routes)

    seed = config.get("seed", 42)
    alns = ALNS(rnd.default_rng(seed))
    # alns.add_destroy_operator(random_removal)
    alns.add_destroy_operator(sisr_destruction)
    alns.add_repair_operator(insertion_w_blinks)
    select = RandomSelect(num_destroy=1, num_repair=1)
    accept = HillClimbing()
    stop = MaxIterations(config["num_iterations"])

    init_state = CvrpState(routes, data, packs, unassigned, config=config)


    result = alns.iterate(init_state, select, accept, stop)
    solution = result.best_state

    return solution.routes, solution.unassigned
