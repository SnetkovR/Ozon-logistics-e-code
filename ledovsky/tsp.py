from tqdm import tqdm

from .data import Data
from .const import WAREHOUSE_ID
from ortools.constraint_solver import pywrapcp, routing_enums_pb2


def nn_sequence(ids, data: Data):
    """From baseline.py"""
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


def _get_routes(solution, routing, manager):
    """Get vehicle routes from a solution and store them in an array."""
    # Get vehicle routes and store them in a two dimensional array whose
    # i,j entry is the jth location visited by vehicle i along its route.
    routes = []
    for route_nbr in range(routing.vehicles()):
        index = routing.Start(route_nbr)
        route = [manager.IndexToNode(index)]
        while not routing.IsEnd(index):
            index = solution.Value(routing.NextVar(index))
            route.append(manager.IndexToNode(index))
        routes.append(route)
    return routes

def ortools_tsp(ids: list[int], data: Data, keep_last: bool = False, long_search: bool = False) -> tuple[list[int], int, int]:

    if keep_last:
        raise NotImplementedError("Need to implement keep last")

    distance_matrix = []
    for i in range(len(ids)):
        row = []
        for j in range(len(ids)):
            row.append(data.safe_dist(ids[i], ids[j]))
        distance_matrix.append(row)

        # last = 0
        # if keep_last:
        #     last = len(ids) - 1

    # manager = pywrapcp.RoutingIndexManager(
    #     len(ids),
    #     1, # num vehicles
    #     [0], # starting idx 
    #     [last], # ending idx
    # )
    manager = pywrapcp.RoutingIndexManager(len(ids), 1, 0)
    def distance_callback(from_index, to_index):
        """Returns the distance between the two nodes."""
        # Convert from routing variable Index to distance matrix NodeIndex.
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        return distance_matrix[from_node][to_node]

    routing = pywrapcp.RoutingModel(manager)
    transit_callback_index = routing.RegisterTransitCallback(distance_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

    # for i in range(1, len(ids)):
    #     routing.AddDisjunction([manager.NodeToIndex(i)], 3000)

    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.use_full_propagation = False
    search_parameters.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    )

    if long_search:
        search_parameters.local_search_metaheuristic = (
            routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH)
        # search_parameters.log_search = True
        if len(ids) > 100:
            search_parameters.time_limit.seconds = 10
        else:
            search_parameters.time_limit.seconds = 3

    solution = routing.SolveWithParameters(search_parameters)
    routes = _get_routes(solution, routing, manager)
    route = routes[0]
    route = route[:-1]
    # if not keep_last:
    #     route = route[:-1]
    assert len(route) == len(ids)
    assert len(set(route)) == len(route)
    return [ids[i] for i in route]


def refine_solution_tsp(solution: dict, data: Data, long_search: bool = False):
    refined = {"routes": []}
    for route in tqdm(solution["routes"], desc="Refining routes"):
        if len(route["route"]) <= 2:
            refined["routes"].append(route)
            continue
        seq = route["route"][:-1]
        new_seq = ortools_tsp(seq, data, long_search=long_search) + [0]
        if data.seq_dist(new_seq) < data.seq_dist(route["route"]):
            refined["routes"].append({
                "courier_id": route["courier_id"],
                "route": new_seq
            })
        else:
            refined["routes"].append(route)
    return refined