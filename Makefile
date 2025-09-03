CXX := g++
CXXFLAGS := -std=c++17 -O2 -march=native -mtune=native -DNDEBUG -Wall -Wextra
LDFLAGS := -pthread

BIN_DIR := bin

DIST_BIN := $(BIN_DIR)/distance_mat
DIST_SRC := cpp/distance_mat.cpp

MP_DIST_BIN := $(BIN_DIR)/mp_dist_mat
MP_DIST_SRC := cpp/mp_dist_mat.cpp


SOLVER_BIN := $(BIN_DIR)/solver
SOLVER_SRC := cpp/solver.cpp

.PHONY: all build clean debug install run

all: build

build: $(DIST_BIN) $(MP_DIST_BIN) $(SOLVER_BIN)

solver: $(SOLVER_BIN)

$(BIN_DIR):
	mkdir -p $(BIN_DIR)

$(DIST_BIN): $(DIST_SRC) | $(BIN_DIR)
	$(CXX) $(CXXFLAGS) $(DIST_SRC) -o $(DIST_BIN) $(LDFLAGS)

$(MP_DIST_BIN): $(MP_DIST_SRC) | $(BIN_DIR)
	$(CXX) $(CXXFLAGS) $(MP_DIST_SRC) -o $(MP_DIST_BIN) $(LDFLAGS)

$(SOLVER_BIN): $(SOLVER_SRC) cpp/alns_core.hpp cpp/vrp_core.hpp | $(BIN_DIR)
	$(CXX) $(CXXFLAGS) $(SOLVER_SRC) -o $(SOLVER_BIN) $(LDFLAGS)

debug: CXXFLAGS := -std=c++17 -O0 -g -Wall -Wextra
debug: $(DIST_BIN) $(MP_DIST_BIN) $(SOLVER_BIN)

clean:
	rm -f $(DIST_BIN) $(MP_DIST_BIN) $(ALNS_DEMO) $(SOLVER_BIN)

install: build
	cp $(DIST_BIN) /usr/local/bin/

run: build
	bash run.sh

# Test build (compile only)
test-compile: $(DIST_SRC)
	$(CXX) $(CXXFLAGS) -c $(DIST_SRC) -o /dev/null

# Show compiler info
info:
	@echo "Compiler: $(CXX)"
	@echo "Flags: $(CXXFLAGS)"

.PHONY: preprocess-ids
preprocess-ids:
	python3 bin/preprocess_ids.py --orders data/raw/orders.json --couriers data/raw/couriers.json --out-dir data/processed

.PHONY: service-time-matrix
service-time-matrix:
	# Convenience target; this populates service_time_matrix.txt via preprocess script
	python3 bin/preprocess_ids.py --orders data/raw/orders.json --couriers data/raw/couriers.json --out-dir data/processed

.PHONY: export-initial
export-initial:
	python3 bin/export_initial_routes.py --solution solution_dict.py \
	  --orders-map data/processed/order_id_map.txt \
	  --couriers-map data/processed/courier_id_map.txt \
	  --out data/processed/initial_routes.txt

.PHONY: export-competition
export-competition:
	python3 bin/routes_to_competition.py \
	  --routes data/processed/optimized_routes.txt \
	  --orders-map data/processed/order_id_map.txt \
	  --couriers-map data/processed/courier_id_map.txt \
	  --out data/processed/optimized_solution.json