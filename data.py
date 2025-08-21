import json
import sqlite3
import time
from functools import lru_cache
from pathlib import Path

import ijson
import psutil
from tqdm import tqdm
import pandas as pd

WAREHOUSE_ID = 0
MAX_WORK_TIME = 12 * 3600
PENALTY = 3000
COURIERS_TO_USE = 280
BATCH = 500000


def ram_mb():
    return psutil.Process().memory_info().rss / (1024 * 1024)


def build_sqlite_stream(durations_json, db_path, max_rows=0):
    size = Path(durations_json).stat().st_size
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=OFF;")
    cur.execute("PRAGMA synchronous=OFF;")
    cur.execute("PRAGMA temp_store=MEMORY;")
    cur.execute("PRAGMA cache_size=-1048576;")
    cur.execute("DROP TABLE IF EXISTS dists;")
    cur.execute("CREATE TABLE dists (f INTEGER, t INTEGER, d INTEGER);")
    conn.commit()
    inserted = 0
    t0 = time.time()
    with Path(durations_json).open("rb") as f, tqdm(
        total=size, unit="B", unit_scale=True, desc="Build SQLite (read)"
    ) as pbar:
        parser = ijson.items(f, "item")
        batch = []
        last_pos = 0
        for rec in parser:
            batch.append((int(rec["from"]), int(rec["to"]), int(rec["dist"])))
            if len(batch) >= BATCH:
                cur.execute("BEGIN;")
                cur.executemany("INSERT INTO dists(f,t,d) VALUES(?,?,?)", batch)
                conn.commit()
                inserted += len(batch)
                batch.clear()
                now = f.tell()
                pbar.update(now - last_pos)
                last_pos = now
                if max_rows and inserted >= max_rows:
                    break
        if batch and (not max_rows or inserted < max_rows):
            need = max_rows - inserted if max_rows else len(batch)
            cur.execute("BEGIN;")
            cur.executemany("INSERT INTO dists(f,t,d) VALUES(?,?,?)", batch[:need])
            conn.commit()
            inserted += min(len(batch), need)
            now = f.tell()
            pbar.update(now - last_pos)
    cur.execute("CREATE INDEX idx_ft ON dists(f,t);")
    conn.commit()
    conn.close()
    tqdm.write(f"Inserted rows: {inserted}, RAM: {ram_mb():.1f} MB")
    tqdm.write(f"SQLite ready in {int(time.time()-t0)}s, RAM: {ram_mb():.1f} MB")


def connect_db(db_path):
    uri = f"file:{Path(db_path).as_posix()}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=OFF;")
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-524288;")
    conn.execute("PRAGMA query_only=ON;")
    return conn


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
        orders_json_path,
        couriers_json_path,
        durations_json_path,
        db_path,
        build_rows=0,
    ):
        # Load orders and build an ID→order map
        print("Load Orders...")
        self.orders = {o["ID"]: o for o in load_json(orders_json_path)["Orders"]}
        print(f"Orders: {len(self.orders)}, RAM: {ram_mb():.1f} MB")
        # Load couriers list
        print("Load Couriers...")
        couriers_json = load_json(couriers_json_path)
        self.couriers = couriers_json["Couriers"]
        print(f"Couriers: {len(self.couriers)}, RAM: {ram_mb():.1f} MB")
        # Ensure the durations database exists
        if not Path(db_path).exists():
            print("Build durations SQLite...")
            build_sqlite_stream(durations_json_path, db_path, max_rows=build_rows)
            print("Build durations SQLite... done")
        else:
            print(f"Use existing SQLite: {db_path}")
        # Connect to the SQLite database
        print("Connect DB...")
        conn = connect_db(db_path)
        self.cur = conn.cursor()
        # Preload warehouse edges for all order IDs
        relevant_ids = list(self.orders.keys())
        self.d0_to, self.d_from0 = preload_warehouse_edges(self.cur, relevant_ids)
        print(f"Warehouse edges: out={len(self.d0_to)}, in={len(self.d_from0)}")
        # Convert couriers list to DataFrame of service times
        self.couriers_df = (
            pd.DataFrame(self.couriers)
            .explode("ServiceTimeInMps")
            .reset_index(drop=True)
            .pipe(lambda df: pd.concat(
                [df.drop("ServiceTimeInMps", axis=1),
                 pd.json_normalize(df["ServiceTimeInMps"])],
                axis=1
            ))
            .rename(columns={"ID": "cid", "MpID": "mpid", "ServiceTime": "service_time"})
        )
        self.couriers_df["service_time"] = self.couriers_df["service_time"].fillna(300).astype(int)
        # Compute micro-polygon stats
        stats = self.couriers_df.groupby("mpid")["service_time"].agg(
            min_mp="min", max_mp="max", mean_mp="mean"
        )
        self.mp_stats = stats.to_dict("index")
        print(f"MP stats computed: {len(self.mp_stats)} micro-polygons")

    @lru_cache(maxsize=2_000_000)
    def direct(self, a, b):
        if a == b:
            return 0
        row = self.cur.execute(
            "SELECT d FROM dists WHERE f=? AND t=?;", (a, b)
        ).fetchone()
        if row:
            return int(row[0])
        row2 = self.cur.execute(
            "SELECT d FROM dists WHERE f=? AND t=?;", (b, a)
        ).fetchone()
        if row2:
            return int(row2[0])
        return None

    @lru_cache(maxsize=2_000_000)
    def safe_dist(self, a, b):
        if a == b:
            return 0
        if a == WAREHOUSE_ID:
            return self.d0_to.get(b, 10_000_000)
        if b == WAREHOUSE_ID:
            return self.d_from0.get(a, 10_000_000)
        d = self.direct(a, b)
        if d is not None:
            return d
        d1 = self.d_from0.get(a)
        d2 = self.d0_to.get(b)
        if d1 is not None and d2 is not None:
            return d1 + d2
        return 10_000_000

    def get_service_time(self, courier_id, mp_id):
        c = next((c for c in self.couriers if c["ID"] == courier_id), None)
        if not c:
            return 300
        for s in c.get("ServiceTimeInMps", []):
            if s.get("MpID") == mp_id:
                st = s.get("ServiceTime", 300)
                return int(st) if isinstance(st, int) and st >= 0 else 300
        return 300

    def orders_dist(self):
        "Return a mapping from each order ID to its safe distance from the warehouse."
        return {oid: self.safe_dist(WAREHOUSE_ID, oid) for oid in self.orders}
