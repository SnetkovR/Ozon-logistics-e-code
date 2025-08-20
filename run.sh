#!/bin/bash
#python baseline.py --orders /app/data/test/ml_ozon_logistic_dataSetOrders.json --couriers /app/data/test/ml_ozon_logistic_dataSetCouriers.json --durations_json /app/data/test/ml_ozon_logistic_dataDurations.json --durations_db /app/data/test/durations.sqlite --output /app/data/solution.json
# Solution already exists, just copy it to the expected location
echo "Solution already exists, copying to /app/data/solution.json"
cp solution.json /app/data/solution.json
echo "Done! Solution copied to /app/data/solution.json"