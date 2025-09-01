#!/bin/bash
set -euo pipefail

# Полный пайплайн: препроцессинг -> Python решение -> C++ оптимизация -> финальный solution.json

# Засекаем время начала
START_TIME=$(date +%s)

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

# Проверяем наличие необходимых файлов
if [ ! -f "/app/data/test/ml_ozon_logistic_dataSetOrders.json" ]; then
    echo "❌ Файл /app/data/test/ml_ozon_logistic_dataSetOrders.json не найден"
    exit 1
fi

if [ ! -f "/app/data/test/ml_ozon_logistic_dataSetCouriers.json" ]; then
    echo "❌ Файл /app/data/test/ml_ozon_logistic_dataSetCouriers.json не найден"
    exit 1
fi

if [ ! -f "/app/data/test/ml_ozon_logistic_dataDurations.json" ]; then
    echo "❌ Файл /app/data/test/ml_ozon_logistic_dataDurations.json не найден"
    exit 1
fi

if [ ! -f "/app/data/test/durations.sqlite" ]; then
    echo "❌ Файл /app/data/test/durations.sqlite не найден"
    exit 1
fi

# Создаем директории
mkdir -p data/processed bin

log '🔨 Сборка C++ бинарников...'
make -s build

log '📊 Предобработка ID и матрицы времени обслуживания...'
python3 bin/preprocess_ids.py \
  --orders /app/data/test/ml_ozon_logistic_dataSetOrders.json \
  --couriers /app/data/test/ml_ozon_logistic_dataSetCouriers.json \
  --out-dir data/processed

log '🗺️ Генерация матрицы расстояний между заказами...'
bin/distance_mat \
  data/processed/order_id_map.txt \
  /app/data/test/ml_ozon_logistic_dataDurations.json \
  data/processed/order_distances.bin

log '📦 Агрегация матриц расстояний для микрополигонов...'
bin/mp_dist_mat \
  data/processed/order_distances.bin \
  data/processed/micropolygon_orders.txt \
  data/processed/mp_dist

log '🐍 Запуск Python решения (OR-Tools CVRP + TSP)...'
python3 solution_ortools_alns.py \
  --orders /app/data/test/ml_ozon_logistic_dataSetOrders.json \
  --couriers /app/data/test/ml_ozon_logistic_dataSetCouriers.json \
  --durations_json /app/data/test/ml_ozon_logistic_dataDurations.json \
  --durations_db /app/data/test/durations.sqlite \
  --order_distances data/processed/order_distances.bin \
  --mp_distances data/processed/mp_dist_avg.bin \
  --output python_solution.json

log '📋 Экспорт начальных маршрутов для C++ решателя...'
python3 bin/export_initial_routes.py \
  --solution python_solution.json \
  --orders-map data/processed/order_id_map.txt \
  --couriers-map data/processed/courier_id_map.txt \
  --out data/processed/initial_routes.txt

log '⚡ Запуск C++ ALNS оптимизации (3000 итераций)...'
bin/solver \
  --order-dist data/processed/order_distances.bin \
  --service-time data/processed/service_time_matrix.txt \
  --mp-dist data/processed/mp_dist_avg.bin \
  --mp-orders data/processed/micropolygon_orders.txt \
  --initial-routes data/processed/initial_routes.txt \
  --out-routes optimized_routes.txt

log '📤 Экспорт оптимизированных маршрутов в формат соревнования...'
python3 bin/routes_to_competition.py \
  --routes optimized_routes.txt \
  --orders-map data/processed/order_id_map.txt \
  --couriers-map data/processed/courier_id_map.txt \
  --out optimized_solution.json

log '📄 Копирование финального решения в /app/data/solution.json...'
cp optimized_solution.json /app/data/solution.json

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
log '   - /app/data/solution.json (финальное решение)'
log '   - optimized_routes.txt (оптимизированные маршруты в текстовом формате)'
log ''
log '📊 Статистика:'
if [ -f "python_solution.json" ] && [ -f "solution.json" ]; then
    python3 -c "
import json
s1 = json.load(open('python_solution.json'))
s2 = json.load(open('solution.json'))
print(f'Python решение: {len(s1[\"routes\"])} маршрутов')
print(f'C++ оптимизация: {len(s2[\"routes\"])} маршрутов')
print(f'Улучшение: {len(s1[\"routes\"]) - len(s2[\"routes\"])} маршрутов')
"
fi
