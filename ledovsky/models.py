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