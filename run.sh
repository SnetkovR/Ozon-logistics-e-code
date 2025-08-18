#!/bin/bash
python baseline.py --orders /app/data/test/ml_ozon_logistic_dataSetOrders.json --couriers /app/data/test/ml_ozon_logistic_dataSetCouriers.json --durations_json /app/data/test/ml_ozon_logistic_dataDurations.json --durations_db /app/data/test/durations.sqlite --output /app/data/solution.json

# Скоринг имеет смысл запускать только в локальной среде. В облаке скоринг решения запускается независимо от бейзлайна.
python scoring.py --orders /app/data/test/ml_ozon_logistic_dataSetOrders.json --couriers /app/data/test/ml_ozon_logistic_dataSetCouriers.json --durations_db /app/data/test/durations.sqlite --submission /app/data/solution.json
