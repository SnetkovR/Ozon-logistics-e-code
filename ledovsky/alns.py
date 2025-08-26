import copy

import numpy.random as rnd
from alns import ALNS
from alns.accept import HillClimbing
from alns.select import RandomSelect
from alns.stop import MaxIterations

from .const import WAREHOUSE_ID
from .data import Data
from .insert import insertion_step
from .models import Pack, Route


class CvrpState:
    """
    Solution state for CVRP. It has two data members, routes and unassigned.
    Routes is a list of list of integers, where each inner list corresponds to
    a single route denoting the sequence of customers to be visited. A route
    does not contain the start and end depot. Unassigned is a list of integers,
    each integer representing an unassigned customer.
    """

    def __init__(
        self, routes: dict[int, Route], data: Data, unassigned: list[Pack] = None
    ):
        self.routes = routes
        self.cids = list(self.routes.keys())
        self.data = data
        self.unassigned = unassigned if unassigned is not None else []

    def copy(self):
        return CvrpState(copy.deepcopy(self.routes), self.data, self.unassigned.copy())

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
    pack_idx = rng.choice(len(route.seq))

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

    route.seq.pop(pack_idx)
    state.unassigned.append(pack)

    return state


def best_insertion(state: CvrpState, rng: rnd.Generator):
    inserted = []
    for i in range(len(state.unassigned)):
        pack = state.unassigned[i]
        routes = insertion_step(state.routes, pack, state.data)
        if routes is not None:
            state.routes = routes
            inserted.append(i)
    state.unassigned = [
        pack for i, pack in enumerate(state.unassigned) if i not in inserted
    ]
    return state


def apply_alns(
    routes: dict[int, Route], data: Data, unassigned: list[Pack] | None = None, seed: int = 42, num_iterations: int = 10000
) -> tuple[dict[int, Route], list[Pack]]:
    alns = ALNS(rnd.default_rng(seed))

    alns.add_destroy_operator(random_removal)
    alns.add_repair_operator(best_insertion)
    select = RandomSelect(num_destroy=1, num_repair=1)
    accept = HillClimbing()
    stop = MaxIterations(num_iterations)

    init_state = CvrpState(routes, data, unassigned)
    result = alns.iterate(init_state, select, accept, stop)
    solution = result.best_state

    return solution.routes, solution.unassigned
