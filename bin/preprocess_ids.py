import os
import argparse
import json
from typing import Set, Tuple, List, Dict


def load_order_and_micropolygon_ids(orders_path: str) -> Tuple[Set[int], Set[int], Dict[int, List[int]]]:
    order_ids: Set[int] = set()
    micropolygon_ids: Set[int] = set()
    mp_to_orders: Dict[int, List[int]] = {}

    with open(orders_path, 'r') as f:
        data = json.load(f)
    for item in data.get('Orders', []):
        if not isinstance(item, dict):
            continue
        order_id = item.get('ID')
        mp_id = item.get('MpId')
        if isinstance(order_id, int):
            order_ids.add(order_id)
        if isinstance(mp_id, int):
            micropolygon_ids.add(mp_id)
            if isinstance(order_id, int):
                lst = mp_to_orders.get(mp_id)
                if lst is None:
                    mp_to_orders[mp_id] = [order_id]
                else:
                    lst.append(order_id)

    return order_ids, micropolygon_ids, mp_to_orders


def load_courier_ids(couriers_path: str) -> Set[int]:
    courier_ids: Set[int] = set()
    with open(couriers_path, 'r') as f:
        data = json.load(f)
    for item in data.get('Couriers', []):
        if not isinstance(item, dict):
            continue
        courier_id = item.get('ID')
        if isinstance(courier_id, int):
            courier_ids.add(courier_id)

    return courier_ids


def write_id_list(ids_in_new_order: List[int], output_path: str) -> None:
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, 'w') as f:
        for original_id in ids_in_new_order:
            f.write(f'{original_id}\n')


def write_micropolygon_orders(order_ids_sorted: List[int], mp_ids_sorted: List[int], mp_to_orders: Dict[int, List[int]], output_path: str) -> None:
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    order_ids_to_index = {order_id: i for i, order_id in enumerate(order_ids_sorted)}
    with open(output_path, 'w') as f:
        for mp_id in mp_ids_sorted:
            orders = mp_to_orders.get(mp_id, [])
            if orders:
                orders_sorted = sorted(orders)
                f.write(' '.join(str(order_ids_to_index[order_id]) for order_id in orders_sorted))
            f.write('\n')


def write_service_time_matrix(couriers_path: str, courier_ids_sorted: List[int], mp_ids_sorted: List[int],  output_path: str) -> None:
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(couriers_path, 'r') as f:
        data = json.load(f)

    id_to_row = {cid: i for i, cid in enumerate(courier_ids_sorted)}
    id_to_col = {mpid: j for j, mpid in enumerate(mp_ids_sorted)}
    rows = len(courier_ids_sorted)
    cols = len(mp_ids_sorted)
    mat = [[0 for _ in range(cols)] for _ in range(rows)]
    for c in data.get('Couriers', []):
        cid = c.get('ID')
        if cid not in id_to_row:
            continue
        r = id_to_row[cid]
        mp_times: Dict[int, int] = {}
        for rec in c.get('ServiceTimeInMps', []):
            mpid = rec.get('MpID')
            stime = rec.get('ServiceTime')
            if isinstance(mpid, int) and isinstance(stime, int):
                mp_times[mpid] = stime
        for mpid, j in id_to_col.items():
            per_order = mp_times.get(mpid, 300)
            mat[r][j] = per_order
    with open(output_path, 'w') as f:
        for r in range(rows):
            f.write(' '.join(str(v) for v in mat[r]))
            f.write('\n')


def main() -> None:
    parser = argparse.ArgumentParser(description='Remap IDs to consecutive ranges and write newline-separated lists.')
    parser.add_argument(
        "--orders",
        help="Path to orders JSON file",
        default="data/test/ml_ozon_logistic_dataSetOrders.json",
    )
    parser.add_argument(
        "--couriers",
        help="Path to couriers JSON file",
        default="data/test/ml_ozon_logistic_dataSetCouriers.json",
    )
    parser.add_argument('--out-dir', default='data/processed')
    parser.add_argument('--orders-out', default=None)
    parser.add_argument('--couriers-out', default=None)
    parser.add_argument('--micropolygons-out', default=None)
    parser.add_argument('--mp-orders-out', default=None)
    parser.add_argument('--service-time-out', default=None)
    args = parser.parse_args()

    order_ids, micropolygon_ids, mp_to_orders = load_order_and_micropolygon_ids(args.orders)
    courier_ids = load_courier_ids(args.couriers)

    order_id_list = sorted(order_ids)
    courier_id_list = sorted(courier_ids)
    micropolygon_id_list = sorted(micropolygon_ids)

    orders_out = args.orders_out or os.path.join(args.out_dir, 'order_id_map.txt')
    couriers_out = args.couriers_out or os.path.join(args.out_dir, 'courier_id_map.txt')
    micropolygons_out = args.micropolygons_out or os.path.join(args.out_dir, 'micropolygon_id_map.txt')
    mp_orders_out = args.mp_orders_out or os.path.join(args.out_dir, 'micropolygon_orders.txt')
    service_time_out = args.service_time_out or os.path.join(args.out_dir, 'service_time_matrix.txt')

    write_id_list(order_id_list, orders_out)
    write_id_list(courier_id_list, couriers_out)
    write_id_list(micropolygon_id_list, micropolygons_out)
    write_micropolygon_orders(order_id_list, micropolygon_id_list, mp_to_orders, mp_orders_out)
    write_service_time_matrix(args.couriers, courier_id_list, micropolygon_id_list, service_time_out)


if __name__ == '__main__':
    main()


