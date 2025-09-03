import argparse
import json


def read_id_list(path: str):
    with open(path, 'r') as f:
        return [int(line.strip()) for line in f if line.strip()]


def convert_routes_to_competition_format(optimized_routes_path: str,
                                       order_id_map_path: str,
                                       courier_id_map_path: str) -> dict:
    """Convert routes text file to competition JSON format and return the data."""
    order_ids = read_id_list(order_id_map_path)
    courier_ids = read_id_list(courier_id_map_path)

    routes = []
    with open(optimized_routes_path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            parts = [int(x) for x in line.split()]
            courier_idx = parts[0]
            order_indices = parts[1:]
            if not order_indices:
                continue
            courier_id = courier_ids[courier_idx] if 0 <= courier_idx < len(courier_ids) else courier_idx
            route_ids = [0] + [order_ids[i] for i in order_indices if 0 <= i < len(order_ids)] + [0]
            routes.append({'courier_id': courier_id, 'route': route_ids})

    return {'routes': routes}


def export_competition(optimized_routes_path: str,
                       order_id_map_path: str,
                       courier_id_map_path: str,
                       out_json_path: str) -> None:
    """Convert routes text file to competition JSON format and save to file."""
    solution_data = convert_routes_to_competition_format(optimized_routes_path, order_id_map_path, courier_id_map_path)
    with open(out_json_path, 'w') as f:
        json.dump(solution_data, f, ensure_ascii=False)


def main():
    p = argparse.ArgumentParser(description='Convert optimized_routes.txt back to competition JSON using ID maps.')
    p.add_argument('--routes', default='data/processed/optimized_routes.txt')
    p.add_argument('--orders-map', default='data/processed/order_id_map.txt')
    p.add_argument('--couriers-map', default='data/processed/courier_id_map.txt')
    p.add_argument('--out', default='data/processed/optimized_solution.json')
    args = p.parse_args()

    export_competition(args.routes, args.orders_map, args.couriers_map, args.out)


if __name__ == '__main__':
    main()


