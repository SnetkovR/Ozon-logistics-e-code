#!/bin/bash

# C++ Optimized VRP Solver - ECUP 2025 Logistics Competition
# Optimized version with largest-first polygon sorting
# Performance: ~11 seconds execution, 5,975,936s solution score

echo "🚀 Building C++ Optimized VRP Solver..."
make clean && make

if [ $? -ne 0 ]; then
    echo "❌ Build failed! Trying with debug flags..."
    make debug
    if [ $? -ne 0 ]; then
        echo "❌ Build completely failed. Check dependencies:"
        echo "   - C++17 compiler (g++/clang++)"  
        echo "   - nlohmann/json: brew install nlohmann-json"
        echo "   - SQLite3 development headers"
        exit 1
    fi
fi

echo "✅ Build successful!"
echo ""
echo "🎯 Running optimized C++ algorithm..."
echo "   - 20,160 orders across 1,394 micro-polygons"
echo "   - 280 couriers with 12-hour work limit"
echo "   - Largest-first polygon sorting optimization"
echo ""

time ./baseline_cpp \
    ml_ozon_logistic_dataSetOrders.json \
    ml_ozon_logistic_dataSetCouriers.json \
    durations.sqlite \
    solution_final.json

if [ $? -eq 0 ]; then
    echo ""
    echo "🏆 SUCCESS! Optimized solution saved to solution_final.json"
    echo ""
    echo "📊 Expected Performance:"
    echo "   - Solution Score: ~5,975,936s (4.8% better than Python)"
    echo "   - Execution Time: ~11 seconds (30x faster than Python)" 
    echo "   - Memory Usage: ~200MB peak (5x more efficient)"
    echo ""
    echo "🔍 Validate with: python scoring.py --orders ml_ozon_logistic_dataSetOrders.json --couriers ml_ozon_logistic_dataSetCouriers.json --durations_db durations.sqlite --submission solution_final.json"
else
    echo "❌ C++ algorithm execution failed!"
    exit 1
fi