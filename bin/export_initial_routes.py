import os
import argparse
import json
from typing import Dict, List, Any


def read_id_list(path: str) -> List[int]:
    with open(path, 'r') as f:
        return [int(line.strip()) for line in f if line.strip()]


def build_reverse_map(ids: List[int]) -> Dict[int, int]:
    return {orig_id: idx for idx, orig_id in enumerate(ids)}


def load_routes(solution_path: str) -> List[Dict[str, Any]]:
    with open(solution_path, 'r') as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise RuntimeError('solution json must be an object with key "routes"')
    routes = data.get('routes', [])
    if not isinstance(routes, list):
        raise RuntimeError('solution json "routes" must be a list')
    return routes



def export_initial_routes(solution_path: str,
                          order_id_map_path: str,
                          courier_id_map_path: str,
                          out_path: str) -> None:
    routes = load_routes(solution_path)

    order_ids = read_id_list(order_id_map_path)
    courier_ids = read_id_list(courier_id_map_path)
    order_rev = build_reverse_map(order_ids)
    courier_rev = build_reverse_map(courier_ids)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w') as f:
        for entry in routes:
            courier_orig = entry.get('courier_id')
            if courier_orig not in courier_rev:
                continue
            courier_idx = courier_rev[courier_orig]
            route_ids = entry.get('route', [])
            mapped: List[int] = []
            for rid in route_ids:
                if rid == 0:
                    continue  # warehouse marker
                idx = order_rev.get(rid)
                if idx is not None:
                    mapped.append(idx)
            # write line: courier_idx then orders
            f.write(str(courier_idx))
            if mapped:
                f.write(' ' + ' '.join(str(x) for x in mapped))
            f.write('\n')


def main() -> None:
    p = argparse.ArgumentParser(description="""Export initial routes from solution file (.json or .py) to zero-based text file.

Example:
  python3 bin/export_initial_routes.py --solution python_solution.json --orders-map data/processed/order_id_map.txt --couriers-map data/processed/courier_id_map.txt --out data/processed/initial_routes.txt
""")
    p.add_argument('--solution', default='solution.json')
    p.add_argument('--orders-map', default='data/processed/order_id_map.txt')
    p.add_argument('--couriers-map', default='data/processed/courier_id_map.txt')
    p.add_argument('--out', default='data/processed/initial_routes.txt')
    args = p.parse_args()

    export_initial_routes(args.solution, args.orders_map, args.couriers_map, args.out)


if __name__ == '__main__':
    main()


