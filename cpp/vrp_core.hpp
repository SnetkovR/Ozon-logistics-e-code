#pragma once

#include <vector>
#include <cstdint>
#include <string>
#include <fstream>
#include <stdexcept>
#include <random>
#include <algorithm>
#include <sstream>
#include <limits>
#include <iostream>

struct Int32Matrix {
    int32_t rows{0};
    int32_t cols{0};
    std::vector<int32_t> data;
    void load_binary(const std::string& path) {
        std::ifstream f(path, std::ios::binary);
        if (!f) throw std::runtime_error("cannot open matrix: " + path);
        f.read(reinterpret_cast<char*>(&rows), 4);
        f.read(reinterpret_cast<char*>(&cols), 4);
        if (rows <= 0 || cols <= 0) throw std::runtime_error("invalid matrix dims");
        data.resize(static_cast<size_t>(rows) * cols);
        f.read(reinterpret_cast<char*>(data.data()), static_cast<std::streamsize>(data.size() * sizeof(int32_t)));
        if (!f) throw std::runtime_error("failed reading matrix body");
    }
    void load_text(const std::string& path) {
        std::ifstream f(path);
        if (!f) throw std::runtime_error("cannot open matrix: " + path);
        std::vector<int32_t> tmp;
        int32_t cols_infer = -1;
        rows = 0;
        std::string line;
        while (std::getline(f, line)) {
            if (line.empty()) { ++rows; continue; }
            int32_t count = 0;
            std::istringstream iss(line);
            int val;
            while (iss >> val) { tmp.push_back(static_cast<int32_t>(val)); ++count; }
            if (cols_infer == -1) cols_infer = count;
            else if (count != cols_infer) throw std::runtime_error("non-rectangular matrix");
            ++rows;
        }
        cols = (cols_infer == -1) ? 0 : cols_infer;
        data.swap(tmp);
    }
    inline int32_t get(int r, int c) const {
        return data[static_cast<size_t>(r) * cols + c];
    }
};

struct VRPState {
    // Order-level routing. Distance matrix is order_dist with node 0 = warehouse, nodes 1..N = orders (zero-based id + 1)
    const Int32Matrix* dist{nullptr};
    const Int32Matrix* service{nullptr}; // rows=couriers, cols=micropolygons; values per-order service seconds
    const Int32Matrix* mp_dist{nullptr}; // optional: micropolygon distance matrix (M x M)
    const std::vector<std::vector<int> >* mp_orders{nullptr}; // optional: mapping mp -> list of orders
    std::vector<int> order_to_mp; // size N_orders; maps order index -> micropolygon index
    std::vector<int> mp_owner; // size N_micropolygons; owner courier index or -1 if unassigned
    int travel_time_limit{43200};
    int unassigned_order_penalty{3000};
    std::vector<std::vector<int> > routes; // per courier: sequence of order indices (0..N-1)
    std::vector<int> unassigned_orders; // not used in polygon-level ops
    std::vector<int> unassigned_mps; // for polygon-level destroy/repair

    long long objective() const {
        const long long INF = (1LL << 62);
        long long total = 0;
        const int K = static_cast<int>(routes.size());
        long long assigned_count = 0;
        long long min_route_cost = std::numeric_limits<long long>::max();
        long long max_route_cost = 0;
        int nonempty_routes = 0;
        for (int k = 0; k < K; ++k) {
            const auto& r = routes[k];
            long long route_cost = 0;
            if (!r.empty()) {
                // Travel
                int first_node = r.front();
                route_cost += dist->get(0, first_node);
                for (size_t i = 0; i + 1 < r.size(); ++i) {
                    int a = r[i];
                    int b = r[i + 1];
                    route_cost += dist->get(a, b);
                }
                int last_node = r.back();
                route_cost += dist->get(last_node, 0);
                // Service
                for (int ord : r) {
                    int mp = order_to_mp[ord];
                    route_cost += service->get(k, mp);
                }
                if (route_cost < min_route_cost) min_route_cost = route_cost;
                if (route_cost > max_route_cost) max_route_cost = route_cost;
                ++nonempty_routes;
            }
            if (route_cost > travel_time_limit) return INF; // infeasible
            total += route_cost;
            assigned_count += static_cast<long long>(r.size());
        }
        if (nonempty_routes >= 2) {
            if (max_route_cost * 10 > min_route_cost * 13) return INF;
        }
        // penalty for unassigned orders
        long long n_orders = static_cast<long long>(order_to_mp.size());
        long long unassigned = n_orders - assigned_count;
        if (unassigned > 0) total += unassigned * static_cast<long long>(unassigned_order_penalty);
        
        return total;
    }
};

inline std::vector<std::vector<int> > load_initial_routes_txt(const std::string& path, int expected_couriers) {
    std::ifstream f(path);
    std::vector<std::vector<int> > routes(static_cast<size_t>(expected_couriers));
    if (!f) return routes;
    std::string line;
    while (std::getline(f, line)) {
        if (line.empty()) continue;
        std::istringstream iss(line);
        int courier_idx;
        if (!(iss >> courier_idx)) continue;
        if (courier_idx < 0 || courier_idx >= expected_couriers) continue;
        int ord;
        while (iss >> ord) {
            routes[courier_idx].push_back(ord);
        }
        std::cout << "Loaded route for courier " << courier_idx << ": " << routes[courier_idx].size() << " orders" << std::endl;
    }
    return routes;
}

inline void save_routes_txt(const std::string& path, const std::vector<std::vector<int> >& routes) {
    std::ofstream f(path);
    if (!f) return;
    for (int k = 0; k < (int)routes.size(); ++k) {
        f << k;
        for (int ord : routes[k]) f << ' ' << ord;
        f << '\n';
    }
}

inline int64_t insert_delta_order(const Int32Matrix& dist, const std::vector<int>& r, int pos, int ord_zero_based) {
    // Map order -> node index in dist: node = 1 + ord_zero_based; warehouse node = 0
    int new_node = ord_zero_based;
    if (r.empty()) return static_cast<int64_t>(dist.get(0, new_node) + dist.get(new_node, 0));
    if (pos == 0) {
        int b = r[0];
        return static_cast<int64_t>(dist.get(0, new_node) + dist.get(new_node, b) - dist.get(0, b));
    }
    if (pos == static_cast<int>(r.size())) {
        int a = r.back();
        return static_cast<int64_t>(dist.get(a, new_node) + dist.get(new_node, 0) - dist.get(a, 0));
    }
    int a = r[pos - 1];
    int b = r[pos];
    return static_cast<int64_t>(dist.get(a, new_node) + dist.get(new_node, b) - dist.get(a, b));
}

inline long long compute_route_cost(const Int32Matrix& dist,
                                    const Int32Matrix& service,
                                    int courier_idx,
                                    const std::vector<int>& route,
                                    const std::vector<int>& order_to_mp) {
    long long route_cost = 0;
    if (!route.empty()) {
        int first_node = route.front();
        route_cost += dist.get(0, first_node);
        for (size_t i = 0; i + 1 < route.size(); ++i) {
            int a = route[i];
            int b = route[i + 1];
            route_cost += dist.get(a, b);
        }
        int last_node = route.back();
        route_cost += dist.get(last_node, 0);
        for (int ord : route) {
            int mp = order_to_mp[ord];
            route_cost += service.get(courier_idx, mp);
        }
    }
    return route_cost;
}


