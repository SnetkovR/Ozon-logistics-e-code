import numpy as np
from typing import Optional

from .const import WAREHOUSE_ID
from .data import Data


class Pack:
    def __init__(self, id, mpid, seq, inter_dist, dist_to_from, mp_stats):
        self.id = id
        self.mpid = mpid
        self.seq = seq
        self.size = len(seq)
        self.inter_dist = inter_dist
        stats = mp_stats.get(mpid)
        self.min_mp = stats["min_mp"]
        self.max_mp = stats["max_mp"]
        self.mean_mp = stats["mean_mp"]
        self.dist_to_from = dist_to_from


    def first(self):
        return self.seq[0]

    def last(self):
        return self.seq[-1]
    
    def service_time(self, cid: int, data: Data):
        return self.size * data.get_service_time(cid, self.mpid)


class Route:
    def __init__(
        self,
        seq: list[Pack],
        total_time: int = 0,
        intra_dist: int = 0,
        inter_dist: int = 0,
        service_time: int = 0,
    ):
        self.seq = seq
        self.total_time = total_time
        self.intra_dist = intra_dist
        self.inter_dist = inter_dist
        self.service_time = service_time

    def update_metrics(self, cid: int, data: Data) -> None:
        # Recompute inter-route distance as sum of pack.inter_dist
        self.inter_dist = sum(pack.inter_dist for pack in self.seq)
        # Recompute intra-route distance including depot returns
        prev = WAREHOUSE_ID
        self.intra_dist = 0
        for pack in self.seq:
            self.intra_dist += data.safe_dist(prev, pack.first())
            prev = pack.last()
        self.intra_dist += data.safe_dist(prev, WAREHOUSE_ID)
        # Recompute service_time
        self.service_time = sum(pack.service_time(cid, data) for pack in self.seq)
        # Total time
        self.total_time = self.inter_dist + self.intra_dist + self.service_time


class Packs:
    @classmethod
    def build(cls, packs: list[Pack], data: Data, routes: Optional[dict[int, Route]] = None):
        # compute distance matrix
        dist_matrix = [[0] * len(packs) for _ in range(len(packs))]
        for i in range(len(packs)):
            for j in range(i + 1, len(packs)):
                dist_matrix[i][j] = data.safe_dist(packs[i].last(), packs[j].first())
                dist_matrix[j][i] = data.safe_dist(packs[j].last(), packs[i].first())
        matrix = np.array(dist_matrix)

        # initialize assignment of packs to couriers
        pack_to_cid: dict[int, int] = {}
        if routes:
            for cid, route in routes.items():
                for pack in route.seq:
                    pack_to_cid[pack.id] = cid

        # build adjacency lists sorted by increasing distance
        adj: dict[int, list[int]] = {}
        for i, pack in enumerate(packs):
            adj[pack.id] = np.argsort(matrix[i])

        instance = cls(packs, matrix, pack_to_cid, adj)

        return instance

    def __init__(self, packs: list[Pack], dist_matrix: np.ndarray, pack_to_cid: dict[int, int], adj: dict[int, list[int]]):
        self._packs = packs
        self._dist_matrix = dist_matrix
        self._pack_to_cid = pack_to_cid
        self._adj = adj
    
    @property
    def dist_matrix(self):
        return self._dist_matrix

    def assign_pack(self, pack_idx: int, cid: int) -> None:
        """
        Assign a pack by its index to a courier id.
        """
        self._pack_to_cid[pack_idx] = cid

    def unassign_pack(self, pack_idx: int) -> None:
        """
        Unassign a pack by removing its courier assignment.
        """
        self._pack_to_cid.pop(pack_idx, None)

    def courier_of_pack(self, pack_idx: int) -> Optional[int]:
        """
        Get the courier id assigned to a pack index, or None if unassigned.
        """
        return self._pack_to_cid.get(pack_idx)

    def packs_of_courier(self, cid: int) -> list[int]:
        """
        Get all pack indices assigned to a given courier id.
        """
        return [idx for idx, c in self._pack_to_cid.items() if c == cid]

    @property
    def packs_list(self) -> list[Pack]:
        """
        List of all packs.
        """
        return self._packs

    @property
    def adj(self) -> dict[int, list[int]]:
        """
        Adjacency list mapping pack.id to list of Packs ordered by increasing distance.
        """
        return self._adj
    
    def copy(self):
        return Packs(self._packs, self._dist_matrix, self._pack_to_cid.copy(), self._adj)
