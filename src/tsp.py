from typing import List, Callable, Optional
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from .data import Data


def basic_tsp(ids: list[int], data: Data) -> list[int]:
    distance_matrix = []
    for i in range(len(ids)):
        row = []
        for j in range(len(ids)):
            row.append(data.get_distance(ids[i], ids[j]))
        distance_matrix.append(row)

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

    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.use_full_propagation = False
    search_parameters.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    )

    solution = routing.SolveWithParameters(search_parameters)
    routes = []
    for route_nbr in range(routing.vehicles()):
        index = routing.Start(route_nbr)
        route = [manager.IndexToNode(index)]
        while not routing.IsEnd(index):
            index = solution.Value(routing.NextVar(index))
            route.append(manager.IndexToNode(index))
        routes.append(route)
    route = routes[0]
    route = route[:-1]
    assert len(route) == len(ids)
    assert len(set(route)) == len(route)
    return [ids[i] for i in route]


def custom_tsp_refinement(ids: List[int], dist_func: Callable[[int, int], int], start_order: Optional[List[int]] = None) -> List[int]:
    """
    Решает задачу коммивояжера с OR-Tools, используя GUIDED_LOCAL_SEARCH.

    ids: список ID точек (без депо)
    dist_func: функция получения расстояния между двумя точками по их ID
    start_order: optional, список ID в желаемом порядке для стартового решения
    """
    def route_cost(route_ids: List[int]) -> int:
        cost = 0
        prev = 0  # depot
        for node in route_ids:
            cost += dist_func(prev, node)
            prev = node
        cost += dist_func(prev, 0)  # возврат в depot
        return cost

    best_route = ids
    best_cost = route_cost(best_route)
    if not ids:
        return []

    # Создаём node_ids: 0 = depot, потом остальные
    node_ids = [0] + ids
    n = len(node_ids)

    # Матрица расстояний
    distance_matrix = [
        [dist_func(node_ids[i], node_ids[j]) for j in range(n)]
        for i in range(n)
    ]

    # Routing
    manager = pywrapcp.RoutingIndexManager(n, 1, 0)
    routing = pywrapcp.RoutingModel(manager)

    def distance_callback(from_index, to_index):
        return distance_matrix[manager.IndexToNode(from_index)][manager.IndexToNode(to_index)]

    transit_callback_index = routing.RegisterTransitCallback(distance_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

    # Параметры поиска
    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search_parameters.time_limit.seconds = 5
    search_parameters.log_search = False  # можно True для дебога
    search_parameters.use_full_propagation = False

    # Если start_order задан, создаём Assignment из него
    if start_order is not None:
        # Преобразуем реальные ID в внутренние индексы RoutingIndexManager
        id_to_index = {nid: idx for idx, nid in enumerate(node_ids)}
        route_indices = [id_to_index[nid] for nid in start_order if nid in id_to_index]
        # Добавляем депо в начало, если его нет
        if route_indices and route_indices[0] != 0:
            route_indices = [0] + route_indices
        initial_assignment = routing.ReadAssignmentFromRoutes([route_indices], True)
        solution = routing.SolveFromAssignmentWithParameters(initial_assignment, search_parameters)
    else:
        # Пусть OR-Tools строит стартовое решение сама
        solution = routing.SolveWithParameters(search_parameters)

    if solution is None:
        raise RuntimeError("No solution found")

    # Извлекаем маршрут
    route = []
    index = routing.Start(0)
    while not routing.IsEnd(index):
        route.append(node_ids[manager.IndexToNode(index)])
        index = solution.Value(routing.NextVar(index))

    new_route = route[1:]  # убираем depot из возвращаемого маршрута

    # Сравниваем стоимость
    if route_cost(new_route) <= best_cost:
        return new_route
    else:
        return best_route
