import json
from pathlib import Path
from typing import Callable, Dict, Sequence, List


PENALTY = 3000

def read_service_times(
    couriers_json_path: str
) -> Dict[int, Dict[int, int]]:
    """
    Read couriers JSON and return mapping mp_id -> {courier_id: service_time}
    """
    data = json.loads(Path(couriers_json_path).read_text(encoding="utf-8"))
    couriers = data.get("Couriers", [])
    service_dict: Dict[int, Dict[int, int]] = {}
    for c in couriers:
        cid = c.get("ID")
        for s in c.get("ServiceTimeInMps", []):
            mpid = s.get("MpID")
            t = int(s.get("ServiceTime", 300))
            service_dict.setdefault(mpid, {})[cid] = t
    return service_dict


def solution_to_routes(solution: Dict) -> Dict[int, Sequence[int]]:
    return {r["courier_id"]: r["route"] for r in solution.get("routes", [])}


def print_routes_stats(
    routes: Dict[int, Sequence[int]],
    dist_func: Callable[[int, int], int],
    get_service_time: Callable[[int, int], int],
    orders: List[int] = [],
) -> None:
    """
    Print route statistics:
      - total travel time (sum of distances along each route)
      - total service time (sum of service_times per courier)
      - combined total time
      - maximum courier total time
      - minimum courier total time
      - number of couriers used
    """
    total_travel = 0
    total_service = 0
    courier_totals = []
    orders_in_routes = set()

    for cid, seq in routes.items():
        # compute travel time for this courier
        travel = sum(dist_func(a, b) for a, b in zip(seq, seq[1:]))
        service = sum(get_service_time(cid, node) for node in seq if node != 0)
        total_travel += travel
        total_service += service
        courier_totals.append(travel + service)
        orders_in_routes.update(seq)

    penalty = 0
    if orders:
        orders_not_in_routes = set(orders) - orders_in_routes
        penalty = PENALTY * len(orders_not_in_routes)

    total_time = total_travel + total_service + penalty
    max_time = max(courier_totals) if courier_totals else 0
    min_time = min(courier_totals) if courier_totals else 0
    n_couriers = len(courier_totals)

    print(f"Travel time: {total_travel}s")
    print(f"Service time: {total_service}s")
    print(f"Penalty: {penalty}s")
    print(f"Total time: {total_time}s")
    print(f"Max courier total time: {max_time}s")
    print(f"Min courier total time: {min_time}s")
    print(f"Number of couriers used: {n_couriers}")
