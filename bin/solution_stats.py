import argparse
import json
from pathlib import Path

from src.data import Data


def _load_routes(obj):
    if isinstance(obj, dict) and 'routes' in obj:
        items = obj['routes']
        if isinstance(items, dict):
            return {int(k): list(v) for k, v in items.items()}
        if isinstance(items, list):
            return {int(e['courier_id']): list(e['route']) for e in items}
    if isinstance(obj, list):
        return {int(e['courier_id']): list(e['route']) for e in obj}
    raise ValueError('unsupported solution format')


def main():
    parser = argparse.ArgumentParser(description='Compute solution stats')
    parser.add_argument('--orders', required=True)
    parser.add_argument('--couriers', required=True)
    parser.add_argument('--order_distances', required=True)
    parser.add_argument('--order_id_map', required=True)
    parser.add_argument('--input', required=True)
    args = parser.parse_args()

    data = Data(args.orders, args.couriers, args.order_distances, args.order_id_map)

    solution = json.loads(Path(args.input).read_text(encoding='utf-8'))
    routes = _load_routes(solution)

    per_courier = []
    total_travel = 0
    total_service = 0
    orders_in_routes = set()

    for cid, seq in routes.items():
        orders_in_routes.update(n for n in seq if n != 0)
        travel = sum(data.get_distance(a, b) for a, b in zip(seq, seq[1:]))
        service = sum(data.get_service_time_by_order(cid, node) for node in seq if node != 0)
        if service == 0:
            continue
        total_travel += travel
        total_service += service
        per_courier.append((cid, travel, service, travel + service))

    if not per_courier:
        print('no routes')
        return

    per_courier.sort(key=lambda x: x[3])
    shortest = per_courier[0]
    longest = per_courier[-1]

    total_orders = set(data.orders.keys())
    unassigned = len(total_orders - orders_in_routes)

    print(f'total: {total_travel + total_service + unassigned * 3000}')
    print(f'travel: {total_travel}')
    print(f'service: {total_service}')
    print(f'unassigned: {unassigned}')
    print(f'couriers_used: {len(per_courier)}')
    print(f'shortest: courier_id={shortest[0]} travel={shortest[1]} service={shortest[2]} total={shortest[3]}')
    print(f'longest: courier_id={longest[0]} travel={longest[1]} service={longest[2]} total={longest[3]}')
    if shortest[3] > 0:
        ratio = longest[3] / shortest[3]
        print(f'longest_shortest_ratio: {ratio:.4f}')


if __name__ == '__main__':
    main()


