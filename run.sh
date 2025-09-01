#!/bin/bash
set -euo pipefail

# Полный пайплайн: препроцессинг -> Python решение -> C++ оптимизация -> финальный solution.json

# Засекаем время начала
START_TIME=$(date +%s)

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

# Директория с исходными данными (можно переопределить через DATA_DIR)
# Если переменная не задана, используем текущую директорию

FINAL_SOLUTION_PATH=${FINAL_SOLUTION_PATH:-"/solution.json"}
DATA_DIR=${DATA_DIR:-"/app/data/test"}

# Пути к входным данным
ORDERS_FILE="$DATA_DIR/ml_ozon_logistic_dataSetOrders.json"
COURIERS_FILE="$DATA_DIR/ml_ozon_logistic_dataSetCouriers.json"
DURATIONS_JSON_FILE="$DATA_DIR/ml_ozon_logistic_dataDurations.json"
DURATIONS_DB_FILE="$DATA_DIR/durations.sqlite"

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
if [ ! -f "$DURATIONS_DB_FILE" ]; then
    echo "❌ Файл $DURATIONS_DB_FILE не найден"
    exit 1
fi

# Директория для промежуточных файлов и бинарников
OUT_DIR=${OUT_DIR:-data/processed}
mkdir -p "$OUT_DIR" bin

log '🔨 Сборка C++ бинарников...'
make -s build

log '📊 Предобработка ID и матрицы времени обслуживания...'
python3 bin/preprocess_ids.py \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE" \
  --out-dir "$OUT_DIR"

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

log '🐍 Запуск Python решения (OR-Tools CVRP + TSP)...'
python3 solution_ortools_alns.py \
  --orders "$ORDERS_FILE" \
  --couriers "$COURIERS_FILE" \
  --durations_json "$DURATIONS_JSON_FILE" \
  --durations_db "$DURATIONS_DB_FILE" \
  --order_distances "$OUT_DIR/order_distances.bin" \
  --mp_distances "$OUT_DIR/mp_dist_avg.bin" \
  --output python_solution.json

log '📋 Экспорт начальных маршрутов для C++ решателя...'
python3 bin/export_initial_routes.py \
  --solution python_solution.json \
  --orders-map "$OUT_DIR/order_id_map.txt" \
  --couriers-map "$OUT_DIR/courier_id_map.txt" \
  --out "$OUT_DIR/initial_routes.txt"

log '⚡ Запуск C++ ALNS оптимизации (3000 итераций)...'
bin/solver \
  --order-dist "$OUT_DIR/order_distances.bin" \
  --service-time "$OUT_DIR/service_time_matrix.txt" \
  --mp-dist "$OUT_DIR/mp_dist_avg.bin" \
  --mp-orders "$OUT_DIR/micropolygon_orders.txt" \
  --initial-routes "$OUT_DIR/initial_routes.txt" \
  --out-routes optimized_routes.txt

log '📤 Экспорт оптимизированных маршрутов в формат соревнования...'
python3 bin/routes_to_competition.py \
  --routes optimized_routes.txt \
  --orders-map "$OUT_DIR/order_id_map.txt" \
  --couriers-map "$OUT_DIR/courier_id_map.txt" \
  --out optimized_solution.json

log "📄 Копирование финального решения в $FINAL_SOLUTION_PATH..."
cp optimized_solution.json "$FINAL_SOLUTION_PATH"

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

log ''
log '📁 Созданные файлы:'
log '   - python_solution.json (решение от Python OR-Tools + TSP)'
log '   - optimized_solution.json (решение после C++ ALNS оптимизации)'
log "   - $FINAL_SOLUTION_PATH (финальное решение)"
log '   - optimized_routes.txt (оптимизированные маршруты в текстовом формате)'
log ''
log '📊 Статистика:'
if [ -f "python_solution.json" ] && [ -f "$FINAL_SOLUTION_PATH" ]; then
    python3 -c "
import json,sys
s1 = json.load(open('python_solution.json'))
s2 = json.load(open(sys.argv[1]))
print(f'Python решение: {len(s1.get(\"routes\", []))} маршрутов')
print(f'C++ оптимизация: {len(s2.get(\"routes\", []))} маршрутов')
print(f'Улучшение: {len(s1.get(\"routes\", [])) - len(s2.get(\"routes\", []))} маршрутов')
" "$FINAL_SOLUTION_PATH"
fi
