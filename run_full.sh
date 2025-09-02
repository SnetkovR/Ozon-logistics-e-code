#!/usr/bin/env bash
set -euo pipefail

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

# Overridable inputs/outputs (export VAR=... to override)
RAW_ORDERS=${RAW_ORDERS:-data/raw/orders.json}
RAW_COURIERS=${RAW_COURIERS:-data/raw/couriers.json}
RAW_DURATIONS=${RAW_DURATIONS:-data/raw/durations.json}
OUT_DIR=${OUT_DIR:-data/processed}
SOLUTION_FILE=${SOLUTION_FILE:-solution_2985722.json}

mkdir -p "$OUT_DIR" bin

log 'Building C++ binaries...'
make -s build

log 'Preprocessing IDs and service-time matrix...'
python3 bin/preprocess_ids.py \
  --orders "$RAW_ORDERS" \
  --couriers "$RAW_COURIERS" \
  --out-dir "$OUT_DIR"

log 'Generating order-to-order distance matrix...'
bin/distance_mat \
  "$OUT_DIR/order_id_map.txt" \
  "$RAW_DURATIONS" \
  "$OUT_DIR/order_distances.bin"

log 'Aggregating micropolygon distance matrices (min/max/first/last/avg)...'
bin/mp_dist_mat \
  "$OUT_DIR/order_distances.bin" \
  "$OUT_DIR/micropolygon_orders.txt" \
  "$OUT_DIR/mp_dist"


log 'Exporting initial routes from solution for warm start...'
python3 bin/export_initial_routes.py \
  --solution "$SOLUTION_FILE" \
  --orders-map "$OUT_DIR/order_id_map.txt" \
  --couriers-map "$OUT_DIR/courier_id_map.txt" \
  --out "$OUT_DIR/initial_routes.txt"


log 'Running VRP ALNS solver...'
bin/solver \
  --order-dist "$OUT_DIR/order_distances.bin" \
  --service-time "$OUT_DIR/service_time_matrix.txt" \
  --mp-dist "$OUT_DIR/mp_dist_min.bin" \
  --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
  --initial-routes "$OUT_DIR/initial_routes.txt" \
  --out-routes "$OUT_DIR/optimized_routes.txt" | cat

log 'Exporting optimized routes to competition JSON...'
python3 bin/routes_to_competition.py \
  --routes "$OUT_DIR/optimized_routes.txt" \
  --orders-map "$OUT_DIR/order_id_map.txt" \
  --couriers-map "$OUT_DIR/courier_id_map.txt" \
  --out "$OUT_DIR/optimized_solution.json"

log 'Done.'
