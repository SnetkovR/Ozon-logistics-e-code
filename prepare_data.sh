#!/bin/bash
set -euo pipefail

# Скрипт для подготовки данных перед запуском оптимизированного solution_ortools_alns.py
# Этот скрипт нужно запустить перед запуском Python файла

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

# Проверяем наличие необходимых файлов
if [ ! -f "ml_ozon_logistic_dataSetOrders.json" ]; then
    echo "❌ Файл ml_ozon_logistic_dataSetOrders.json не найден"
    exit 1
fi

if [ ! -f "ml_ozon_logistic_dataSetCouriers.json" ]; then
    echo "❌ Файл ml_ozon_logistic_dataSetCouriers.json не найден"
    exit 1
fi

if [ ! -f "ml_ozon_logistic_dataDurations.json" ]; then
    echo "❌ Файл ml_ozon_logistic_dataDurations.json не найден"
    exit 1
fi

if [ ! -f "durations.sqlite" ]; then
    echo "❌ Файл durations.sqlite не найден"
    exit 1
fi

# Создаем директории
mkdir -p data/processed bin

log '🔨 Сборка C++ бинарников...'
make -s build

log '📊 Предобработка ID и матрицы времени обслуживания...'
python3 bin/preprocess_ids.py \
  --orders ml_ozon_logistic_dataSetOrders.json \
  --couriers ml_ozon_logistic_dataSetCouriers.json \
  --out-dir data/processed

log '🗺️ Генерация матрицы расстояний между заказами...'
bin/distance_mat \
  data/processed/order_id_map.txt \
  ml_ozon_logistic_dataDurations.json \
  data/processed/order_distances.bin

log '📦 Агрегация матриц расстояний для микрополигонов...'
bin/mp_dist_mat \
  data/processed/order_distances.bin \
  data/processed/micropolygon_orders.txt \
  data/processed/mp_dist

log '✅ Подготовка данных завершена!'
log '📁 Созданные файлы:'
log '   - data/processed/order_distances.bin (матрица расстояний между заказами)'
log '   - data/processed/mp_dist_avg.bin (матрица расстояний между микрополигонами)'
log '   - data/processed/order_id_map.txt (маппинг ID заказов)'
log '   - data/processed/courier_id_map.txt (маппинг ID курьеров)'
log '   - data/processed/micropolygon_orders.txt (группировка заказов по микрополигонам)'
log '   - data/processed/service_time_matrix.txt (матрица времени обслуживания)'

log ''
log '🚀 Теперь можно запускать оптимизированное решение:'
log 'python solution_ortools_alns.py \\'
log '  --orders ml_ozon_logistic_dataSetOrders.json \\'
log '  --couriers ml_ozon_logistic_dataSetCouriers.json \\'
log '  --durations_json ml_ozon_logistic_dataDurations.json \\'
log '  --durations_db durations.sqlite \\'
log '  --output solution.json'
