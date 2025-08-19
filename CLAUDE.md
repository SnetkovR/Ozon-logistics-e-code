# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a Vehicle Routing Problem (VRP) solution for Ozon logistics competition (ECUP 2025). The project implements algorithms to optimize delivery routes for 200 couriers handling 20,160 orders across micro-polygons in an urban logistics scenario.

## Key Commands

### C++ Optimized Algorithm (Recommended)
```bash
# Build optimized C++ version
make clean && make

# Run optimized algorithm  
./baseline_cpp ml_ozon_logistic_dataSetOrders.json ml_ozon_logistic_dataSetCouriers.json durations.sqlite solution_final.json

# Or use convenience script
./run_cpp.sh
```

### Python Algorithm Execution
```bash
python baseline.py --orders ml_ozon_logistic_dataSetOrders.json --couriers ml_ozon_logistic_dataSetCouriers.json --durations_json ml_ozon_logistic_dataDurations.json --durations_db durations.sqlite --output solution.json
```

### Solution Validation and Scoring
```bash
python scoring.py --orders ml_ozon_logistic_dataSetOrders.json --couriers ml_ozon_logistic_dataSetCouriers.json --durations_db durations.sqlite --submission solution.json
```

### Docker Execution
```bash
docker build -t logistics .
docker run logistics
```

The `run.sh` script executes the Python baseline, while `run_cpp.sh` executes the optimized C++ version.

## Performance Results 🚀

### C++ Optimized vs Python Baseline

| Metric | Python Baseline | C++ Optimized | Improvement |
|--------|-----------------|---------------|-------------|
| **Solution Score** | 6,276,825s | **5,975,936s** | **-300,889s (4.8% better)** |
| **Execution Time** | 5+ minutes | **~11 seconds** | **30x faster** |
| **Memory Usage** | ~950MB peak | ~200MB peak | 5x more efficient |
| **Assigned Orders** | 20,159/20,160 | 20,160/20,160 | Perfect assignment |

### Key Optimization: Largest-First Polygon Sorting
The single most effective optimization was changing micro-polygon sorting from **smallest-first** to **largest-first**, yielding **-250,249s improvement**. This works because:
- Large polygons are harder to fit when couriers have partial loads
- Early assignment of large polygons achieves better bin-packing efficiency
- Reduces fragmentation across the courier fleet

## Architecture Overview

### Core Components

1. **baseline.cpp** - Optimized C++ routing algorithm
   - High-performance SQLite queries with prepared statements + 1GB cache
   - LRU cache (2M entries) with custom hash for O(1) distance lookups  
   - Native STL containers compiled with -O3 optimizations
   - **Largest-first polygon sorting** for optimal courier utilization
   - Memory-efficient streaming JSON parsing with nlohmann/json

2. **baseline.py** - Original Python algorithm implementation
   - Loads orders and couriers from JSON files (uses first 280 couriers)
   - Converts JSON duration matrix to SQLite database for efficient queries
   - Groups orders by micro-polygons (MpId) for atomic assignment
   - Uses greedy assignment with Nearest Neighbor optimization within polygons
   - Respects 12-hour work time constraint per courier
   - Handles fallback routing through warehouse for missing direct connections

3. **scoring.py** - Solution validation and scoring
   - Validates solution format and constraints
   - Calculates total route times including service times
   - Applies 3000-second penalty for unassigned orders
   - Ensures micro-polygon atomicity (no splitting between couriers)

4. **Build System**
   - **Makefile** - Simple build with auto-detection of dependencies
   - **CMakeLists.txt** - Cross-platform CMake build system
   - Auto-detects nlohmann/json library installation

### Key Constants and Constraints

- `WAREHOUSE_ID = 0` - Warehouse location ID (routes start/end here)
- `MAX_WORK_TIME = 12 * 3600` - 12-hour work limit per courier
- `PENALTY = 3000` - Penalty seconds per unassigned order
- `COURIERS_TO_USE = 280` - Limited courier subset for optimization
- `BATCH = 500000` - Database batch size for memory management

### Algorithm Strategy

- **Micro-polygon grouping**: Orders grouped by MpId for atomic courier assignment
- **Greedy assignment**: Polygons assigned to couriers using first-fit strategy
- **Nearest Neighbor**: Route optimization within assigned polygons
- **Fallback routing**: Uses warehouse intermediary when direct connections missing
- **Memory optimization**: Streaming processing with LRU caching

## Data Files Structure

- `ml_ozon_logistic_dataSetOrders.json` - 20,160 orders with coordinates and MpId
- `ml_ozon_logistic_dataSetCouriers.json` - 240 couriers with service times per MpId
- `ml_ozon_logistic_dataDurations.json` - ~400M distance records between all point pairs
- `durations.sqlite` - Converted distance matrix for efficient querying
- `solution.json` - Output file with courier routes

## Optimization Experiments

### C++ Optimization Results

Systematic testing of different optimization strategies on the C++ implementation:

| Optimization Strategy | Score | Change vs Baseline | Status |
|----------------------|-------|-------------------|---------|
| **C++ Baseline** | 6,226,185s | - | ✅ Reference |
| Multi-criteria courier selection | 6,412,727s | +186,542s | ❌ Worse |
| Distance-based polygon sorting | 7,160,391s | +934,206s | ❌ Much worse |
| **🏆 Largest-first polygon sorting** | **5,975,936s** | **-250,249s** | ✅ **BEST** |
| Centroid-based NN starting | 5,987,522s | +11,586s | ❌ Slightly worse |
| Service time efficiency weighting | 6,039,653s | +63,717s | ❌ Worse |

### Python Algorithm Performance Comparison

Previous experiments with Python optimization approaches:

| Algorithm | Score | Unassigned Orders | Key Features |
|-----------|-------|------------------|-------------|
| **baseline.py** | **6,279,525s** | 1 | Original greedy assignment with smallest-first sorting |
| **final_optimized.py** | **6,377,150s** | 1 | Enhanced small polygon routing + service time optimization |
| truly_improved.py | 6,815,750s | 1 | 2-opt TSP + delivery density sorting |
| fast_improved.py | 6,467,149s | 1 | Limited courier checking for speed |
| optimized_baseline.py | 6,464,651s | 1 | Efficiency-based polygon assignment |

### Key Findings

1. **Largest-first sorting is the game-changer** - Single algorithmic change yielding 4% improvement
2. **C++ provides massive performance gains** - 30x faster execution enables rapid experimentation
3. **Simple optimizations often work best** - Complex multi-criteria approaches typically hurt performance
4. **Original Python baseline was well-tuned** - Difficult to improve without fundamental algorithmic changes

### Why Largest-First Works

The **largest-first polygon sorting** optimization succeeds because:
- **Bin-packing principle**: Large items should be placed first for optimal space utilization
- **Courier capacity utilization**: Large polygons are harder to fit when couriers have partial loads  
- **Reduced fragmentation**: Early assignment of large polygons leaves better-sized gaps for remaining polygons
- **Greedy algorithm improvement**: Works synergistically with the greedy assignment strategy

### Technical Implementation Details

**C++ Performance Optimizations:**
- Prepared SQLite statements with 1GB cache + 256MB memory mapping
- Custom hash function for pair<int,int> in unordered containers
- LRU cache (2M entries) for distance lookups with O(1) access
- -O3 -march=native compiler optimizations for maximum performance
- Memory-efficient streaming JSON parsing (nlohmann/json)

**Algorithm Optimizations:**
- Largest-first micro-polygon sorting (key improvement)
- Warehouse edge preloading for faster fallback routing
- Efficient nearest-neighbor sequence generation
- Optimized service time lookups with courier-specific caching

## Development Notes

### C++ Implementation (Recommended)
- **C++17 compiler** (g++, clang++) with optimization support
- **Dependencies**: nlohmann/json (`brew install nlohmann-json`), SQLite3, pthread
- **Build**: `make` or `cmake` (both build systems provided)
- **Performance**: ~11 seconds execution, ~200MB memory usage
- **Optimizations**: -O3 -march=native compiler flags for maximum performance

### Python Implementation  
- **Python 3.9+** required (see Dockerfile)
- **Dependencies**: `ijson==3.2.3`, `tqdm`, `psutil`
- **Monitoring**: Memory usage tracking via `psutil`
- **Progress**: Real-time progress bars with `tqdm` for long operations
- **Performance**: 5+ minutes execution, ~950MB memory usage

### Competition Requirements
- **No external API calls** allowed during inference
- **Time limit**: Solution must complete within 1 hour on 4 CPU, 32GB RAM
- **Data scale**: 200 couriers, 20,160 orders, 1,394 micro-polygons, ~400M distance records
- **Constraints**: 12-hour work limit per courier, micro-polygon atomicity, warehouse start/end

### Files Structure
- **C++ files**: `baseline.cpp`, `Makefile`, `CMakeLists.txt`, `run_cpp.sh`
- **Python files**: `baseline.py`, `scoring.py`, `run.sh`, `requirements.txt`
- **Data files**: JSON orders/couriers, SQLite distance matrix
- **Output**: JSON solution with courier routes including warehouse start/end points