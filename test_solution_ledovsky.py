from ledovsky import WAREHOUSE_ID, Route, find_optimal_insertion, insertion_step, MAX_WORK_TIME, routes_to_output


class DummyPack:
    def __init__(self, first, last):
        self._first = first
        self._last = last

    def first(self):
        return self._first

    def last(self):
        return self._last


class DummyData:
    def __init__(self, dist_map):
        self.dist_map = dist_map

    def safe_dist(self, a, b):
        # lookup both (a,b) and (b,a), default to a large number for missing
        return self.dist_map.get((a, b)) or self.dist_map.get((b, a)) or 0


def test_empty_sequence():
    new_pack = DummyPack(5, 6)
    data = DummyData({(WAREHOUSE_ID, 5): 10, (6, WAREHOUSE_ID): 20})
    idx, add = find_optimal_insertion([], new_pack, data)
    assert idx == 0
    assert add == 30


def test_insert_middle():
    pack1 = DummyPack(1, 2)
    pack2 = DummyPack(3, 4)
    new_pack = DummyPack(5, 6)
    dist_map = {(2, 5): 3, (6, 3): 4, (0, 5): 10, (6, 0): 20}
    data = DummyData(dist_map)
    seq = [pack1, pack2]
    idx, add = find_optimal_insertion(seq, new_pack, data)
    assert idx == 1
    assert add == 7


def test_insertion_step_simple():
    # Single empty route should get the pack and total_time set correctly
    data = DummyData({(WAREHOUSE_ID, 5): 10, (6, WAREHOUSE_ID): 20})
    # Make service time zero for simplicity
    data.get_service_time = lambda cid, mpid: 0

    pack = DummyPack(5, 6)
    pack.size = 1
    pack.mpid = 0

    routes = {42: Route(seq=[], total_time=0)}
    new_routes = insertion_step(routes.copy(), pack, data)

    assert 42 in new_routes
    route = new_routes[42]
    assert route.seq == [pack]
    # cost = safe_dist(0->5) + safe_dist(6->0) + service_time(0) = 10 + 20 + 0
    assert route.total_time == 30

def test_insertion_step_no_fit():
    # No courier can fit the pack due to MAX_WORK_TIME limit
    data = DummyData({(WAREHOUSE_ID, 5): 10, (6, WAREHOUSE_ID): 20})
    data.get_service_time = lambda cid, mpid: 0

    pack = DummyPack(5, 6)
    pack.size = 1
    pack.mpid = 0

    # Route already at max work time
    routes = {1: Route(seq=[], total_time=MAX_WORK_TIME)}
    result = insertion_step(routes.copy(), pack, data)
    assert result is None

def test_routes_to_output():
    # Simple routes_to_output conversion
    pack1 = DummyPack(0, 0)
    pack1.seq = [1, 2]
    pack2 = DummyPack(0, 0)
    pack2.seq = [3]
    routes = {
        10: Route(seq=[pack1], total_time=0),
        20: Route(seq=[pack2], total_time=0),
    }
    output = routes_to_output(routes)
    expected = [
        {"courier_id": 10, "route": [WAREHOUSE_ID, 1, 2, WAREHOUSE_ID]},
        {"courier_id": 20, "route": [WAREHOUSE_ID, 3, WAREHOUSE_ID]},
    ]
    assert all(item in output for item in expected)
    assert len(output) == 2
