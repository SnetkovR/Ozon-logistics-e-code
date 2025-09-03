#!/bin/bash
set -euo pipefail

# Полный пайплайн: препроцессинг -> Python решение -> TSP -> перераспределение короткого маршрута -> балансировка нагрузки -> C++ ALNS -> финальный solution.json

# Засекаем время начала
START_TIME=$(date +%s)

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

# Директория с исходными данными (можно переопределить через DATA_DIR)
# Если переменная не задана, используем текущую директорию

DATA_DIR=${DATA_DIR:-"data/test"}
OUT_DIR=${OUT_DIR:-data/processed}
FINAL_SOLUTION_PATH=${FINAL_SOLUTION_PATH:-"data/solution.json"}
export PYTHONPATH=.

# Пути к входным данным
ORDERS_FILE="$DATA_DIR/ml_ozon_logistic_dataSetOrders.json"
COURIERS_FILE="$DATA_DIR/ml_ozon_logistic_dataSetCouriers.json"
DURATIONS_JSON_FILE="$DATA_DIR/ml_ozon_logistic_dataDurations.json"

# Проверяем наличие необходимых файлов
if [ ! -f "$ORDERS_FILE" ]; then
    echo "❌ Файл $ORDERS_FILE не найден"
    exit 1
fi
if [ ! -f "$COURIERS_FILE" ]; then
    echo "❌ Файл $COURIERS_FILE не найден"
    exit 1
fi
if [ ! -f "$DURATIONS_JSON_FILE" ]; then
    echo "❌ Файл $DURATIONS_JSON_FILE не найден"
    exit 1
fi

# Директория для промежуточных файлов и бинарников
mkdir -p "$OUT_DIR" bin

log '🔨 Сборка C++ бинарников...'
make -s build

log '📊 Предобработка ID и матрицы времени обслуживания...'
python3 bin/preprocess_ids.py \
  --out-dir "$OUT_DIR" \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE"

log '🗺️ Генерация матрицы расстояний между заказами...'
bin/distance_mat \
  "$OUT_DIR/order_id_map.txt" \
  "$DURATIONS_JSON_FILE" \
  "$OUT_DIR/order_distances.bin"

log '📦 Агрегация матриц расстояний для микрополигонов...'
bin/mp_dist_mat \
  "$OUT_DIR/order_distances.bin" \
  "$OUT_DIR/micropolygon_orders.txt" \
  "$OUT_DIR/mp_dist"

log '🐍 Запуск Python решения OR-Tools CVRP'
python3 bin/cvrp.py \
  --output solution_cvrp.json \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE"

log 'Запуск решения TSP'
python3 bin/tsp_refine.py \
  --input solution_cvrp.json \
  --output solution_tsp.json \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE"

log 'Промежуточный результат CVRP+TSP'
python3 bin/print_results.py \
  --input solution_tsp.json

log '🔄 Перераспределение самого короткого маршрута...'
source venv/bin/activate && python redistribute_shortest_route.py \
  --input solution_tsp.json \
  --output solution_tsp_redistributed.json \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE" \
  --order-distances "$OUT_DIR/order_distances.bin" \
  --order-id-map "$OUT_DIR/order_id_map.txt"

log 'Промежуточный результат после перераспределения'
python3 bin/print_results.py \
  --input solution_tsp_redistributed.json

log '⚖️ Балансировка нагрузки после перераспределения...'
source venv/bin/activate && python load_balancer_improved.py \
  --solution solution_tsp_redistributed.json \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE" \
  --durations_db "$DATA_DIR/durations.sqlite" \
  --output solution_tsp_balanced.json

log 'Промежуточный результат после балансировки'
python3 bin/print_results.py \
  --input solution_tsp_balanced.json

log '📋 Экспорт начальных маршрутов для C++ решателя (4 разных состояния)...'
for i in {1..4}; do
  python3 bin/export_initial_routes.py \
    --solution solution_tsp_balanced_state_${i}.json \
    --orders-map "$OUT_DIR/order_id_map.txt" \
    --couriers-map "$OUT_DIR/courier_id_map.txt" \
    --out "$OUT_DIR/initial_routes_${i}.txt"
done

log '🚀 Запуск ALNS на C++ (4 параллельных процесса с разными начальными состояниями)...'
# Запускаем 4 ALNS процесса параллельно с разными начальными состояниями
bin/solver \
  --order-dist "$OUT_DIR/order_distances.bin" \
  --service-time "$OUT_DIR/service_time_matrix.txt" \
  --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
  --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
  --initial-routes "$OUT_DIR/initial_routes_1.txt" \
  --out-routes optimized_routes_1.txt &

bin/solver \
  --order-dist "$OUT_DIR/order_distances.bin" \
  --service-time "$OUT_DIR/service_time_matrix.txt" \
  --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
  --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
  --initial-routes "$OUT_DIR/initial_routes_2.txt" \
  --out-routes optimized_routes_2.txt &

bin/solver \
  --order-dist "$OUT_DIR/order_distances.bin" \
  --service-time "$OUT_DIR/service_time_matrix.txt" \
  --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
  --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
  --initial-routes "$OUT_DIR/initial_routes_3.txt" \
  --out-routes optimized_routes_3.txt &

bin/solver \
  --order-dist "$OUT_DIR/order_distances.bin" \
  --service-time "$OUT_DIR/service_time_matrix.txt" \
  --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
  --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
  --initial-routes "$OUT_DIR/initial_routes_4.txt" \
  --out-routes optimized_routes_4.txt &

# Ждем завершения всех процессов
wait

log '📊 Сравнение результатов 4 ALNS запусков...'
# Сравниваем результаты и выбираем лучший
python3 -c "
import os
best_file = None
best_lines = float('inf')

for i in range(1, 5):
    file_path = f'optimized_routes_{i}.txt'
    if os.path.exists(file_path):
        with open(file_path, 'r') as f:
            lines = len(f.readlines())
        print(f'ALNS {i}: {lines} lines (less = better)')
        if lines < best_lines:
            best_lines = lines
            best_file = file_path

if best_file:
    print(f'Best result: {best_file} ({best_lines} lines)')
    os.system(f'cp {best_file} optimized_routes.txt')
else:
    print('No ALNS results found')
"

log '📤 Экспорт оптимизированных маршрутов в формат соревнования...'
python3 bin/routes_to_competition.py \
  --routes optimized_routes.txt \
  --orders-map "$OUT_DIR/order_id_map.txt" \
  --couriers-map "$OUT_DIR/courier_id_map.txt" \
  --out "$OUT_DIR/optimized_solution.json"

log '📤 Экспорт оптимизированных маршрутов в формат соревнования...'
python3 bin/print_results.py \
  --input "$OUT_DIR/optimized_solution.json" \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE"

log "📄 Копирование финального решения в $FINAL_SOLUTION_PATH..."
cp "$OUT_DIR/optimized_solution.json" "$FINAL_SOLUTION_PATH"

log '✅ Пайплайн завершен!'

# Вычисляем общее время выполнения
END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))
MINUTES=$((DURATION / 60))
SECONDS=$((DURATION % 60))

log ''
log '⏱️ Время выполнения:'
if [ $MINUTES -gt 0 ]; then
    log "   ${MINUTES} мин ${SECONDS} сек"
else
    log "   ${SECONDS} сек"
fi