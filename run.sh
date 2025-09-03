#!/bin/bash
set -euo pipefail

# Полный пайплайн: препроцессинг -> Python решение -> TSP -> перераспределение короткого маршрута -> балансировка нагрузки -> C++ ALNS -> финальный solution.json

# Засекаем время начала
START_TIME=$(date +%s)

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

# Директория с исходными данными (можно переопределить через DATA_DIR)
# Если переменная не задана, используем текущую директорию

DATA_DIR=${DATA_DIR:-"/app/data/test"}
OUT_DIR=${OUT_DIR:-data/processed}
FINAL_SOLUTION_PATH=${FINAL_SOLUTION_PATH:-"/app/data/solution.json"}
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
python3 bin/redistribute_shortest_route.py \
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
python3 bin/load_balancer_improved.py \
  --solution solution_tsp_redistributed.json \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE" \
  --durations_db "$DATA_DIR/durations.sqlite" \
  --output solution_tsp_balanced.json

log 'Промежуточный результат после балансировки'
python3 bin/print_results.py \
  --input solution_tsp_balanced.json

log '📋 Экспорт начальных маршрутов для C++ решателя...'
python3 bin/export_initial_routes.py \
  --solution solution_tsp_balanced.json \
  --orders-map "$OUT_DIR/order_id_map.txt" \
  --couriers-map "$OUT_DIR/courier_id_map.txt" \
  --out "$OUT_DIR/initial_routes.txt"

log '🚀 Запуск ALNS на C++ в 4 параллельных процессах с разными seed\'ами...'
# Создаем директорию для параллельных решений
mkdir -p "$OUT_DIR/parallel_solutions"
  
# Запускаем 4 параллельных процесса solver с разными seed'ами
log '  Instance 1: seed=12345'
log '  Instance 2: seed=23456'
log '  Instance 3: seed=34567'
log '  Instance 4: seed=45678'
(
  bin/solver \
    --order-dist "$OUT_DIR/order_distances.bin" \
    --service-time "$OUT_DIR/service_time_matrix.txt" \
    --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
    --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
    --initial-routes "$OUT_DIR/initial_routes.txt" \
    --out-routes "$OUT_DIR/parallel_solutions/routes_1.txt" \
    --seed 12345 &
  
  bin/solver \
    --order-dist "$OUT_DIR/order_distances.bin" \
    --service-time "$OUT_DIR/service_time_matrix.txt" \
    --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
    --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
    --initial-routes "$OUT_DIR/initial_routes.txt" \
    --out-routes "$OUT_DIR/parallel_solutions/routes_2.txt" \
    --seed 23456 &
  
  bin/solver \
    --order-dist "$OUT_DIR/order_distances.bin" \
    --service-time "$OUT_DIR/service_time_matrix.txt" \
    --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
    --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
    --initial-routes "$OUT_DIR/initial_routes.txt" \
    --out-routes "$OUT_DIR/parallel_solutions/routes_3.txt" \
    --seed 34567 &
  
  bin/solver \
    --order-dist "$OUT_DIR/order_distances.bin" \
    --service-time "$OUT_DIR/service_time_matrix.txt" \
    --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
    --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
    --initial-routes "$OUT_DIR/initial_routes.txt" \
    --out-routes "$OUT_DIR/parallel_solutions/routes_4.txt" \
    --seed 45678 &
  
  wait
)

log '✅ Все 4 параллельных процесса завершены'

log '📤 Экспорт оптимизированных маршрутов в формат соревнования...'
for run_number in 1 2 3 4
do
python3 bin/routes_to_competition.py \
  --routes "$OUT_DIR/parallel_solutions/routes_$run_number.txt" \
  --orders-map "$OUT_DIR/order_id_map.txt" \
  --couriers-map "$OUT_DIR/courier_id_map.txt" \
  --out "$OUT_DIR/parallel_solutions/optimized_solution_$run_number.json"
done

for run_number in 1 2 3 4
do
python3 bin/print_results.py \
  --input "$OUT_DIR/parallel_solutions/optimized_solution_$run_number.json" \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE"
done

# Выбираем лучшее решение (с наименьшим total time)
log '🔍 Выбор лучшего решения из 4 вариантов по total time...'
python3 bin/parallel_solution_manager.py \
  --parallel-dir "$OUT_DIR/parallel_solutions" \
  --final-solution "$FINAL_SOLUTION_PATH" \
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
