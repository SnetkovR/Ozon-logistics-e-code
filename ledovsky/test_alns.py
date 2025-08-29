import pytest
from ledovsky.alns import remove_string, sisr_destruction, CvrpState


class DummyRng:
    def random(self):
        return 0.0
    def integers(self, low, high=None):
        return low
    
    def shuffle(self, a):
        return None


class DummyPack:
    def __init__(self, id):
        self.id = id

class DummyRoute:
    def __init__(self, seq):
        self.seq = seq

def test_remove_string_basic():
    routes = {
        1: DummyRoute([DummyPack(1), DummyPack(2), DummyPack(3)])
    }
    removed = remove_string(routes, cid=1, pack_id=2, length=1, rng=DummyRng())
    assert [p.id for p in removed] == [2]
    assert [p.id for p in routes[1].seq] == [1, 3]

def test_remove_string_length_gt_seq(monkeypatch):
    routes = {
        1: DummyRoute([DummyPack(1), DummyPack(2), DummyPack(3)])
    }
    removed = remove_string(routes, cid=1, pack_id=2, length=5, rng=DummyRng())
    assert [p.id for p in removed] == [1, 2, 3]
    assert routes[1].seq == []

def test_remove_string_exceptions():
    # Missing courier id
    with pytest.raises(KeyError):
        remove_string({}, cid=1, pack_id=1, length=1, rng=DummyRng())
    # Pack id not in route
    routes = {1: DummyRoute([DummyPack(2)])}
    with pytest.raises(ValueError):
        remove_string(routes, cid=1, pack_id=1, length=1, rng=DummyRng())

def test_sisr_destruction_simple():
    from ledovsky.models import Pack, Route, Packs

    class DummyData:
        def safe_dist(self, a, b):
            return 0
        def get_service_time(self, cid, mpid):
            return 0

    # Prepare packs and state
    stats = {0: {"min_mp": 0, "max_mp": 0, "mean_mp": 0}}
    data = DummyData()
    packs = [Pack(0, 0, [0], 0, 0, stats)]
    routes = {1: Route([packs[0]])}
    packs_obj = Packs(packs, data, routes)
    state = CvrpState(routes, data, packs_obj, config={"l_max": 1, "avg_n_removed": 1})
    rng = DummyRng()

    new_state = sisr_destruction(state, rng)
    # one pack should be removed
    assert len(new_state.unassigned) == 1
    assert new_state.unassigned[0].id == 0
    # route is now empty
    assert new_state.routes[1].seq == []
