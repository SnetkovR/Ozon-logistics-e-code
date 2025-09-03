#!/usr/bin/env python3
"""
Скрипт для перераспределения самого короткого маршрута.

Читает solution_tsp.json, находит самый короткий маршрут и перераспределяет его
заказы по другим маршрутам с total_distance < 33231, учитывая, что микрополигоны
нужно переносить целиком.

Использование:
    python redistribute_shortest_route.py --input solution_tsp.json --output solution_redistributed.json
"""

import json
import argparse
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

# Добавляем путь к src для импорта утилит
sys.path.append('src')

from data import Data


def calculate_route_distance(route: List[int], courier_id: int, data: Data) -> Tuple[int, int, int]:
    """
    Вычисляет total-distance для маршрута:
    - travel_time: сумма расстояний между соседними точками
    - service_time: сумма времени обслуживания для всех заказов
    - total_distance: travel_time + service_time
    """
    if len(route) <= 1:
        return 0, 0, 0
    
    # Вычисляем travel time (расстояния между соседними точками)
    travel_time = 0
    for i in range(len(route) - 1):
        travel_time += data.get_distance(route[i], route[i + 1])
    
    # Вычисляем service time (время обслуживания заказов)
    service_time = 0
    for node in route:
        if node != 0:  # 0 - это депо, не заказ
            service_time += data.get_service_time_by_order(courier_id, node)
    
    total_distance = travel_time + service_time
    
    return travel_time, service_time, total_distance


def find_shortest_route(solution_data: Dict, data: Data) -> Tuple[int, List[int], int]:
    """
    Находит самый короткий маршрут в решении.
    
    Returns:
        (courier_id, route, total_distance)
    """
    min_distance = float('inf')
    shortest_courier_id = None
    shortest_route = None
    
    for route_info in solution_data['routes']:
        courier_id = route_info['courier_id']
        route = route_info['route']
        
        _, _, total_distance = calculate_route_distance(route, courier_id, data)
        
        if total_distance < min_distance:
            min_distance = total_distance
            shortest_courier_id = courier_id
            shortest_route = route
    
    return shortest_courier_id, shortest_route, min_distance


def find_short_routes(solution_data: Dict, data: Data, threshold: int = 33231) -> List[Tuple[int, List[int], int]]:
    """
    Находит все маршруты с total_distance < threshold.
    
    Returns:
        List of (courier_id, route, total_distance)
    """
    short_routes = []
    
    for route_info in solution_data['routes']:
        courier_id = route_info['courier_id']
        route = route_info['route']
        
        _, _, total_distance = calculate_route_distance(route, courier_id, data)
        
        if total_distance < threshold:
            short_routes.append((courier_id, route, total_distance))
    
    # Сортируем по total_distance (от меньшего к большему)
    short_routes.sort(key=lambda x: x[2])
    
    return short_routes


def analyze_micropolygons(route: List[int], data: Data) -> Tuple[Set[int], Dict[int, List[int]]]:
    """
    Анализирует микрополигоны в маршруте.
    
    Returns:
        (set_of_mpids, dict_of_mpid_to_orders)
    """
    orders = [order_id for order_id in route if order_id != 0]
    mpids = set()
    mpid_to_orders = {}
    
    for order_id in orders:
        if order_id in data.order_to_mpid:
            mpid = data.order_to_mpid[order_id]
            mpids.add(mpid)
            if mpid not in mpid_to_orders:
                mpid_to_orders[mpid] = []
            mpid_to_orders[mpid].append(order_id)
    
    return mpids, mpid_to_orders


def redistribute_micropolygons(mpids: Set[int], mpid_to_orders: Dict[int, List[int]], 
                              target_routes: List[Tuple[int, List[int], int]]) -> Dict[int, List[int]]:
    """
    Распределяет микрополигоны по целевым маршрутам.
    
    Returns:
        dict: {courier_id: [list_of_orders_to_add]}
    """
    # Сортируем микрополигоны по количеству заказов (от большего к меньшему)
    sorted_mpids = sorted(mpids, key=lambda x: len(mpid_to_orders[x]), reverse=True)
    
    # Инициализируем распределение
    route_assignments = {courier_id: [] for courier_id, _, _ in target_routes}
    route_loads = {courier_id: 0 for courier_id, _, _ in target_routes}
    
    # Распределяем микрополигоны по маршрутам
    for mpid in sorted_mpids:
        orders_in_mpid = mpid_to_orders[mpid]
        
        # Находим маршрут с наименьшей нагрузкой
        min_load_courier = min(route_loads.keys(), key=lambda x: route_loads[x])
        
        # Добавляем микрополигон к этому маршруту
        route_assignments[min_load_courier].extend(orders_in_mpid)
        route_loads[min_load_courier] += len(orders_in_mpid)
    
    return route_assignments


def create_redistributed_solution(solution_data: Dict, shortest_courier_id: int, 
                                 target_routes: List[Tuple[int, List[int], int]], 
                                 route_assignments: Dict[int, List[int]]) -> Dict:
    """
    Создает новое решение с перераспределенными маршрутами.
    """
    new_solution_data = {"routes": []}
    
    for route_info in solution_data['routes']:
        courier_id = route_info['courier_id']
        route = route_info['route']
        
        # Если это самый короткий маршрут - пропускаем его
        if courier_id == shortest_courier_id:
            continue
        
        # Если это один из целевых маршрутов - добавляем к нему заказы
        if courier_id in route_assignments and route_assignments[courier_id]:
            new_route = route.copy()
            
            # Добавляем заказы в маршрут (перед возвратом в депо)
            if new_route[-1] == 0:  # Если маршрут заканчивается депо
                new_route = new_route[:-1] + route_assignments[courier_id] + [0]
            else:
                new_route = new_route + route_assignments[courier_id] + [0]
            
            new_solution_data["routes"].append({
                "courier_id": courier_id,
                "route": new_route
            })
        else:
            # Для всех остальных маршрутов - оставляем как есть
            new_solution_data["routes"].append(route_info)
    
    return new_solution_data


def verify_solution(original_data: Dict, new_data: Dict) -> bool:
    """
    Проверяет, что все заказы сохранены в новом решении.
    """
    # Подсчитываем заказы в исходном решении
    original_orders = set()
    for route_info in original_data['routes']:
        for order_id in route_info['route']:
            if order_id != 0:
                original_orders.add(order_id)
    
    # Подсчитываем заказы в новом решении
    new_orders = set()
    for route_info in new_data['routes']:
        for order_id in route_info['route']:
            if order_id != 0:
                new_orders.add(order_id)
    
    return original_orders == new_orders


def main():
    parser = argparse.ArgumentParser(description="Перераспределение самого короткого маршрута")
    parser.add_argument("--input", required=True, help="Путь к входному JSON файлу (solution_tsp.json)")
    parser.add_argument("--output", required=True, help="Путь к выходному JSON файлу")
    parser.add_argument("--threshold", type=int, default=33231, 
                       help="Порог для определения коротких маршрутов (по умолчанию 33231)")
    parser.add_argument("--orders", default="data/test/ml_ozon_logistic_dataSetOrders.json",
                       help="Путь к файлу заказов")
    parser.add_argument("--couriers", default="data/test/ml_ozon_logistic_dataSetCouriers.json",
                       help="Путь к файлу курьеров")
    parser.add_argument("--order-distances", default="data/processed/order_distances.bin",
                       help="Путь к матрице расстояний")
    parser.add_argument("--order-id-map", default="data/processed/order_id_map.txt",
                       help="Путь к маппингу ID заказов")
    
    args = parser.parse_args()
    
    print("=== ПЕРЕРАСПРЕДЕЛЕНИЕ САМОГО КОРОТКОГО МАРШРУТА ===")
    
    # Загружаем данные
    print(f"Загружаем данные из {args.input}...")
    with open(args.input, 'r', encoding='utf-8') as f:
        solution_data = json.load(f)
    
    print(f"Загружено {len(solution_data['routes'])} маршрутов")
    
    # Инициализируем объект Data
    print("Инициализируем объект Data...")
    data = Data(
        orders_json_path=args.orders,
        couriers_json_path=args.couriers,
        order_distances_path=args.order_distances,
        order_id_map_path=args.order_id_map
    )
    
    # Находим самый короткий маршрут
    print("Находим самый короткий маршрут...")
    shortest_courier_id, shortest_route, shortest_distance = find_shortest_route(solution_data, data)
    
    print(f"Самый короткий маршрут:")
    print(f"  Курьер ID: {shortest_courier_id}")
    print(f"  Total distance: {shortest_distance} сек")
    print(f"  Количество заказов: {len([x for x in shortest_route if x != 0])}")
    
    # Находим короткие маршруты (исключая самый короткий)
    print(f"Находим маршруты с total_distance < {args.threshold}...")
    short_routes = find_short_routes(solution_data, data, args.threshold)
    
    # Исключаем самый короткий маршрут
    target_routes = [(cid, route, dist) for cid, route, dist in short_routes 
                     if cid != shortest_courier_id]
    
    print(f"Найдено {len(target_routes)} коротких маршрутов для перераспределения:")
    for courier_id, route, distance in target_routes:
        orders_count = len([x for x in route if x != 0])
        print(f"  Курьер {courier_id:3d}: {distance:6.0f} сек (заказов: {orders_count:2d})")
    
    if not target_routes:
        print("❌ Не найдено коротких маршрутов для перераспределения!")
        return 1
    
    # Анализируем микрополигоны в самом коротком маршруте
    print("\nАнализируем микрополигоны в самом коротком маршруте...")
    mpids, mpid_to_orders = analyze_micropolygons(shortest_route, data)
    
    print(f"Микрополигоны в самом коротком маршруте: {sorted(mpids)}")
    print(f"Количество микрополигонов: {len(mpids)}")
    
    for mpid in sorted(mpids):
        orders_count = len(mpid_to_orders[mpid])
        print(f"  Микрополигон {mpid}: {orders_count} заказов")
    
    # Перераспределяем микрополигоны
    print("\nПерераспределяем микрополигоны...")
    route_assignments = redistribute_micropolygons(mpids, mpid_to_orders, target_routes)
    
    print("План перераспределения:")
    for courier_id, orders_to_add in route_assignments.items():
        if orders_to_add:
            print(f"  Курьер {courier_id}: добавляем {len(orders_to_add)} заказов")
    
    # Создаем новое решение
    print("\nСоздаем новое решение...")
    new_solution_data = create_redistributed_solution(
        solution_data, shortest_courier_id, target_routes, route_assignments
    )
    
    # Проверяем корректность
    print("Проверяем корректность...")
    if verify_solution(solution_data, new_solution_data):
        print("✅ Все заказы сохранены корректно")
    else:
        print("❌ Обнаружены различия в заказах!")
        return 1
    
    # Сохраняем новое решение
    print(f"Сохраняем новое решение в {args.output}...")
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(new_solution_data, f, ensure_ascii=False, indent=2)
    
    # Выводим статистику
    print(f"\n=== СТАТИСТИКА ===")
    print(f"Маршрутов в исходном решении: {len(solution_data['routes'])}")
    print(f"Маршрутов в новом решении: {len(new_solution_data['routes'])}")
    print(f"Удален 1 маршрут (самый короткий)")
    
    # Подсчитываем заказы
    original_orders = set()
    for route_info in solution_data['routes']:
        for order_id in route_info['route']:
            if order_id != 0:
                original_orders.add(order_id)
    
    new_orders = set()
    for route_info in new_solution_data['routes']:
        for order_id in route_info['route']:
            if order_id != 0:
                new_orders.add(order_id)
    
    print(f"Заказов в исходном решении: {len(original_orders)}")
    print(f"Заказов в новом решении: {len(new_orders)}")
    
    print(f"\n✅ Перераспределение завершено успешно!")
    print(f"Новый файл сохранен: {args.output}")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
