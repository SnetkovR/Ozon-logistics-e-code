import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np


WAREHOUSE_ID = 0
MAX_WORK_TIME = 12 * 3600
PENALTY = 3000
COURIERS_TO_USE = 280
BATCH = 500000


class DistanceMatrix:
    def __init__(self, path: str):
        header = np.fromfile(path, dtype='<i4', count=2)
        if header.size != 2:
            raise ValueError('invalid matrix header')
        rows, cols = int(header[0]), int(header[1])
        matrix = np.fromfile(path, dtype='<i4', count=rows * cols, offset=8)
        if matrix.size != rows * cols:
            raise ValueError('invalid matrix data')
        self.rows = rows
        self.cols = cols
        self.matrix = matrix.reshape(rows, cols)
        print(self.matrix.shape)

    def dist(self, from_index: int, to_index: int) -> int:
        return int(self.matrix[from_index, to_index])


class OptimizedDistanceManager:
    """Оптимизированный менеджер для работы с матрицами расстояний"""
    
    def __init__(self, order_distances_path: str, mp_distances_path: str = None, order_id_map_path: str = None):
        """
        Инициализация менеджера расстояний
        
        Args:
            order_distances_path: путь к бинарной матрице расстояний между заказами
            mp_distances_path: путь к бинарной матрице расстояний между микрополигонами
            order_id_map_path: путь к файлу маппинга ID заказов
        """
        print("Loading distance matrices...")
        self.order_matrix = DistanceMatrix(order_distances_path)
        print(f"Order distance matrix loaded: {self.order_matrix.rows}x{self.order_matrix.cols}")
        
        if mp_distances_path and Path(mp_distances_path).exists():
            self.mp_matrix = DistanceMatrix(mp_distances_path)
            print(f"Micropolygon distance matrix loaded: {self.mp_matrix.rows}x{self.mp_matrix.cols}")
        else:
            self.mp_matrix = None
            print("Micropolygon distance matrix not found, will use fallback")
        
        # Загружаем маппинг ID заказов
        self.order_id_to_index = {}
        if order_id_map_path and Path(order_id_map_path).exists():
            with open(order_id_map_path, 'r') as f:
                for index, line in enumerate(f):
                    order_id = int(line.strip())
                    self.order_id_to_index[order_id] = index
            print(f"Loaded order ID mapping: {len(self.order_id_to_index)} orders")
        else:
            print("Order ID mapping not found, using direct mapping")
        
        # Кэш для часто используемых расстояний
        self._distance_cache = {}
    
    @lru_cache(maxsize=10000)
    def get_order_distance(self, from_idx: int, to_idx: int) -> int:
        """Получить расстояние между заказами по индексам"""
        return self.order_matrix.dist(from_idx, to_idx)
    
    def get_distance(self, from_id: int, to_id: int) -> int:
        """Получить расстояние между заказами по ID (с fallback на SQLite)"""
        if from_id in self.order_id_to_index and to_id in self.order_id_to_index:
            from_idx = self.order_id_to_index[from_id]
            to_idx = self.order_id_to_index[to_id]
            return self.get_order_distance(from_idx, to_idx)
        else:
            # Fallback на SQLite если ID не найдены в маппинге
            return 10000  # большое расстояние как fallback
    
    def get_mp_distance(self, from_mp: int, to_mp: int) -> int:
        """Получить расстояние между микрополигонами"""
        if self.mp_matrix is not None:
            return self.mp_matrix.dist(from_mp, to_mp)
        else:
            # Fallback: использовать максимальное расстояние
            return 10000
    
    
    def get_distance_between_orders(self, order1_id: int, order2_id: int) -> int:
        """Получить расстояние между двумя заказами по их ID"""
        if order1_id == WAREHOUSE_ID:
            idx1 = 0
        else:
            idx1 = self.order_id_to_index.get(order1_id, order1_id)
        
        if order2_id == WAREHOUSE_ID:
            idx2 = 0
        else:
            idx2 = self.order_id_to_index.get(order2_id, order2_id)
        
        return self.get_order_distance(idx1, idx2)



def preload_warehouse_edges(cur, relevant_ids):
    d0_to = {}
    for t, d in cur.execute("SELECT t,d FROM dists WHERE f=?;", (WAREHOUSE_ID,)):
        d0_to[int(t)] = int(d)
    d_from0 = {}

    def pair_lookup(a, b):
        row = cur.execute("SELECT d FROM dists WHERE f=? AND t=?;", (a, b)).fetchone()
        if row:
            return int(row[0])
        row2 = cur.execute("SELECT d FROM dists WHERE f=? AND t=?;", (b, a)).fetchone()
        if row2:
            return int(row2[0])
        return None

    for a in relevant_ids:
        if a == WAREHOUSE_ID:
            d_from0[a] = 0
            continue
        val = pair_lookup(a, WAREHOUSE_ID)
        if val is not None:
            d_from0[int(a)] = val
    return d0_to, d_from0


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class Data:
    def __init__(
        self,
        orders_json_path: str,
        couriers_json_path: str,
        order_distances_path: str,
        order_id_map_path: Optional[str] = None
    ):
        # Load orders
        orders_data = json.loads(Path(orders_json_path).read_text(encoding='utf-8'))
        self.orders = {o['ID']: o for o in orders_data.get('Orders', [])}
        # Map each order ID to its micropolygon ID
        self.order_to_mpid: Dict[int, int] = {oid: o.get("MpId", WAREHOUSE_ID) for oid, o in self.orders.items()}
        # Map each MpId to its list of orders
        self.mpid_to_orders: Dict[int, List[int]] = {}
        for oid, mpid in self.order_to_mpid.items():
            self.mpid_to_orders.setdefault(mpid, []).append(oid)

        # Unique list of micropolygon IDs excluding warehouse
        self.mpids = sorted([mpid for mpid in self.mpid_to_orders.keys() if mpid != WAREHOUSE_ID])

        # Load couriers and service times
        couriers_data = json.loads(Path(couriers_json_path).read_text(encoding='utf-8'))
        self.couriers = couriers_data.get('Couriers', [])
        self.service_times: Dict[int, Dict[int, int]] = {}
        self.courier_ids = []
        for c in self.couriers:
            cid = c.get('ID')
            self.courier_ids.append(cid)
            for s in c.get('ServiceTimeInMps', []):
                mpid = s.get('MpID')
                t = int(s.get('ServiceTime', 300))
                self.service_times.setdefault(mpid, {})[cid] = t

        # Load order distance matrix
        self.order_matrix = DistanceMatrix(order_distances_path)

        # Load order ID mapping
        self.order_id_to_index: Dict[int, int] = {}

        lines = Path(order_id_map_path).read_text().splitlines()
        for idx, line in enumerate(lines):
            oid = int(line.strip())
            self.order_id_to_index[oid] = idx

    def get_distance(self, from_id: int, to_id: int) -> int:
        if from_id in self.order_id_to_index and to_id in self.order_id_to_index:
            return self.order_matrix.dist(
                self.order_id_to_index[from_id],
                self.order_id_to_index[to_id]
            )
        raise ValueError(f"wtf from_id {from_id} to_id {to_id} from_id in the map {from_id in self.order_id_to_index} to_id in the map {to_id in self.order_id_to_index}")
        return 10_000_000  # fallback large distance


    def get_service_time(self, courier_id: int, mp_id: int) -> int:
        return self.service_times.get(mp_id, {}).get(courier_id, 300)

    def seq_dist(self, seq: List[int]) -> int:
        if len(seq) < 2:
            return 0
        return sum(self.get_distance(a, b) for a, b in zip(seq[:-1], seq[1:]))

    def get_service_time_by_order(self, courier_id: int, order_id: int) -> int:
        """
        Get service time for a courier serving a specific order.
        """
        mp_id = self.order_to_mpid.get(order_id, WAREHOUSE_ID)
        return self.get_service_time(courier_id, mp_id)

