#!/bin/bash
#python baseline.py --orders /app/data/test/ml_ozon_logistic_dataSetOrders.json --couriers /app/data/test/ml_ozon_logistic_dataSetCouriers.json --durations_json /app/data/test/ml_ozon_logistic_dataDurations.json --durations_db /app/data/test/durations.sqlite --output /app/data/solution.json
# Solution already exists, just copy it to the expected location
echo "Solution already exists"
echo "Keeping container alive for 15 minutes..."
sleep 900