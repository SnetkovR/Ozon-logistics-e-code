import pytest
import numpy as np
from .models import Pack, Packs

class DummyData:
    def safe_dist(self, a, b):
        # deterministic distance for testing
        return a * 100 + b

def make_pack(id, first, last):
    """
    Helper to create a Pack with a simple seq [first, last]
    and minimal mp_stats.
    """
    mpid = id
    seq = [first, last]
    inter_dist = None
    dist_to_from = None
    mp_stats = {mpid: {"min_mp": 0, "max_mp": 0, "mean_mp": 0}}
    return Pack(id, mpid, seq, inter_dist, dist_to_from, mp_stats)

def test_dist_matrix():
    data = DummyData()
    packs = [make_pack(0, 1, 2), make_pack(1, 3, 4)]
    p = Packs(packs, data)
    dm = p.dist_matrix
    # Verify type and shape
    assert isinstance(dm, np.ndarray)
    assert dm.shape == (2, 2)
    # off-diagonal equals safe_dist(last_i, first_j)
    expected = data.safe_dist(2, 3)
    assert dm[0, 1] == expected
    expected = data.safe_dist(4, 1)
    assert dm[1, 0] == expected
    # diagonal zeros
    assert dm[0, 0] == 0
    assert dm[1, 1] == 0

def test_assignment_from_routes():
    data = DummyData()
    packs = [make_pack(0, 1, 2), make_pack(1, 3, 4)]
    routes = {10: [packs[0]], 20: [packs[1], packs[0]]}
    p = Packs(packs, data, routes)
    # pack 0 assigned last to courier 20, pack 1 to 20
    assert p.courier_of_pack(0) == 20
    assert p.courier_of_pack(1) == 20
    assert set(p.packs_of_courier(20)) == {0, 1}
    # unassigned courier returns empty list
    assert p.packs_of_courier(999) == []

def test_manual_assignment():
    data = DummyData()
    packs = [make_pack(0, 5, 6)]
    p = Packs(packs, data)
    # initially unassigned
    assert p.courier_of_pack(0) is None
    # assign and verify
    p.assign_pack(0, 99)
    assert p.courier_of_pack(0) == 99
    assert p.packs_of_courier(99) == [0]

def test_packs_and_adj():
    data = DummyData()
    packs = [make_pack(0, 1, 2), make_pack(1, 3, 4)]
    p = Packs(packs, data)
    # packs property returns original list
    assert p.packs_list == packs
    # adjacency lists
    assert isinstance(p.adj[0], np.ndarray)
    assert p.adj[0].tolist() == [0, 1]
    assert p.adj[1].tolist() == [1, 0]
