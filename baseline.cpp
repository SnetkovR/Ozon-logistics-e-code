#include <iostream>
#include <fstream>
#include <string>
#include <vector>
#include <unordered_map>
#include <unordered_set>
#include <algorithm>
#include <nlohmann/json.hpp>
#include <chrono>
#include <memory>
#include <cmath>
#include <sqlite3.h>

using json = nlohmann::json;
using namespace std;

constexpr int WAREHOUSE_ID = 0;
constexpr int MAX_WORK_TIME = 12 * 3600; // 12 hours
constexpr int PENALTY = 3000;
constexpr int COURIERS_TO_USE = 280;
constexpr int CACHE_SIZE = 2000000;

// Custom hash function for pair<int,int>
struct PairHash {
    size_t operator()(const pair<int,int>& p) const {
        return hash<long long>()(((long long)p.first << 32) | p.second);
    }
};

struct Order {
    int id;
    double lat, lng;
    int mp_id;
};

struct Courier {
    int id;
    unordered_map<int, int> service_times; // mp_id -> service_time
};

// LRU Cache implementation  
template<typename K, typename V, typename Hash = std::hash<K>>
class LRUCache {
private:
    struct Node {
        K key;
        V value;
        shared_ptr<Node> prev, next;
        Node(K k, V v) : key(k), value(v) {}
    };
    
    unordered_map<K, shared_ptr<Node>, Hash> cache;
    shared_ptr<Node> head, tail;
    size_t capacity;
    
    void moveToHead(shared_ptr<Node> node) {
        removeNode(node);
        addToHead(node);
    }
    
    void removeNode(shared_ptr<Node> node) {
        node->prev->next = node->next;
        node->next->prev = node->prev;
    }
    
    void addToHead(shared_ptr<Node> node) {
        node->prev = head;
        node->next = head->next;
        head->next->prev = node;
        head->next = node;
    }
    
    shared_ptr<Node> removeTail() {
        auto last = tail->prev;
        removeNode(last);
        return last;
    }
    
public:
    LRUCache(size_t cap) : capacity(cap) {
        head = make_shared<Node>(K{}, V{});
        tail = make_shared<Node>(K{}, V{});
        head->next = tail;
        tail->prev = head;
    }
    
    bool get(const K& key, V& value) {
        auto it = cache.find(key);
        if (it != cache.end()) {
            moveToHead(it->second);
            value = it->second->value;
            return true;
        }
        return false;
    }
    
    void put(const K& key, const V& value) {
        auto it = cache.find(key);
        if (it != cache.end()) {
            it->second->value = value;
            moveToHead(it->second);
        } else {
            auto node = make_shared<Node>(key, value);
            if (cache.size() >= capacity) {
                auto tail_node = removeTail();
                cache.erase(tail_node->key);
            }
            cache[key] = node;
            addToHead(node);
        }
    }
};

class VRPSolver {
private:
    sqlite3* db;
    unordered_map<int, Order> orders;
    vector<Courier> couriers;
    unordered_map<int, int> d0_to; // warehouse -> other
    unordered_map<int, int> d_from0; // other -> warehouse
    LRUCache<pair<int,int>, int, PairHash> distance_cache{CACHE_SIZE};
    
    // Prepared statements for better performance
    sqlite3_stmt* stmt_direct_lookup;
    sqlite3_stmt* stmt_reverse_lookup;
    
    int direct_distance(int a, int b) {
        if (a == b) return 0;
        
        // Check cache first
        pair<int,int> cache_key = make_pair(min(a,b), max(a,b));
        int cached_dist;
        if (distance_cache.get(cache_key, cached_dist)) {
            return cached_dist;
        }
        
        // Query database with prepared statements
        sqlite3_bind_int(stmt_direct_lookup, 1, a);
        sqlite3_bind_int(stmt_direct_lookup, 2, b);
        
        int dist = -1;
        if (sqlite3_step(stmt_direct_lookup) == SQLITE_ROW) {
            dist = sqlite3_column_int(stmt_direct_lookup, 0);
        } else {
            // Try reverse direction
            sqlite3_reset(stmt_reverse_lookup);
            sqlite3_bind_int(stmt_reverse_lookup, 1, b);
            sqlite3_bind_int(stmt_reverse_lookup, 2, a);
            if (sqlite3_step(stmt_reverse_lookup) == SQLITE_ROW) {
                dist = sqlite3_column_int(stmt_reverse_lookup, 0);
            }
            sqlite3_reset(stmt_reverse_lookup);
        }
        sqlite3_reset(stmt_direct_lookup);
        
        if (dist != -1) {
            distance_cache.put(cache_key, dist);
        }
        return dist;
    }
    
    int safe_distance(int a, int b) {
        if (a == b) return 0;
        
        int direct = direct_distance(a, b);
        if (direct != -1) return direct;
        
        // Fallback through warehouse
        auto it_from = d_from0.find(a);
        auto it_to = d0_to.find(b);
        if (it_from != d_from0.end() && it_to != d0_to.end()) {
            return it_from->second + it_to->second;
        }
        
        return 10000000; // Very large penalty
    }
    
    void preload_warehouse_edges() {
        sqlite3_stmt* stmt;
        
        // Load warehouse -> others
        const char* query1 = "SELECT t, d FROM dists WHERE f = ?";
        if (sqlite3_prepare_v2(db, query1, -1, &stmt, nullptr) == SQLITE_OK) {
            sqlite3_bind_int(stmt, 1, WAREHOUSE_ID);
            while (sqlite3_step(stmt) == SQLITE_ROW) {
                int to = sqlite3_column_int(stmt, 0);
                int dist = sqlite3_column_int(stmt, 1);
                d0_to[to] = dist;
            }
        }
        sqlite3_finalize(stmt);
        
        // Load others -> warehouse (check both directions)
        for (auto& [order_id, order] : orders) {
            if (order_id == WAREHOUSE_ID) continue;
            int dist = direct_distance(order_id, WAREHOUSE_ID);
            if (dist != -1) {
                d_from0[order_id] = dist;
            }
        }
    }
    
    int get_service_time(int courier_id, int mp_id) {
        for (auto& courier : couriers) {
            if (courier.id == courier_id) {
                auto it = courier.service_times.find(mp_id);
                return (it != courier.service_times.end()) ? it->second : 300;
            }
        }
        return 300;
    }
    
    int calculate_route_time(int courier_id, const vector<int>& route_orders) {
        if (route_orders.empty()) {
            return safe_distance(WAREHOUSE_ID, WAREHOUSE_ID);
        }
        
        int total_time = 0;
        int current_pos = WAREHOUSE_ID;
        
        for (int order_id : route_orders) {
            total_time += safe_distance(current_pos, order_id);
            total_time += get_service_time(courier_id, orders[order_id].mp_id);
            current_pos = order_id;
        }
        
        total_time += safe_distance(current_pos, WAREHOUSE_ID);
        return total_time;
    }
    
    vector<int> nearest_neighbor_sequence(const vector<int>& order_ids) {
        if (order_ids.empty()) return {};
        
        vector<int> result;
        unordered_set<int> remaining(order_ids.begin(), order_ids.end());
        
        // Find closest to warehouse as starting point
        int best_start = *min_element(order_ids.begin(), order_ids.end(),
            [this](int a, int b) { return safe_distance(WAREHOUSE_ID, a) < safe_distance(WAREHOUSE_ID, b); });
        
        result.push_back(best_start);
        remaining.erase(best_start);
        
        int current = best_start;
        while (!remaining.empty()) {
            int next = *min_element(remaining.begin(), remaining.end(),
                [this, current](int a, int b) { return safe_distance(current, a) < safe_distance(current, b); });
            result.push_back(next);
            remaining.erase(next);
            current = next;
        }
        
        return result;
    }
    
    int calculate_internal_cost(const vector<int>& sequence) {
        int cost = 0;
        for (size_t i = 0; i < sequence.size() - 1; i++) {
            cost += safe_distance(sequence[i], sequence[i + 1]);
        }
        return cost;
    }
    
    int calculate_service_time(int courier_id, const vector<int>& sequence) {
        int total = 0;
        for (int order_id : sequence) {
            total += get_service_time(courier_id, orders[order_id].mp_id);
        }
        return total;
    }
    
public:
    bool load_orders(const string& filename) {
        ifstream file(filename);
        if (!file.is_open()) return false;
        
        json j;
        file >> j;
        
        for (auto& order_data : j["Orders"]) {
            Order order;
            order.id = order_data["ID"];
            order.lat = order_data["Lat"];
            order.lng = order_data["Long"];
            order.mp_id = order_data["MpId"];
            orders[order.id] = order;
        }
        
        cout << "Loaded " << orders.size() << " orders" << endl;
        return true;
    }
    
    bool load_couriers(const string& filename) {
        ifstream file(filename);
        if (!file.is_open()) return false;
        
        json j;
        file >> j;
        
        int count = 0;
        for (auto& courier_data : j["Couriers"]) {
            if (count >= COURIERS_TO_USE) break;
            
            Courier courier;
            courier.id = courier_data["ID"];
            
            for (auto& service_data : courier_data["ServiceTimeInMps"]) {
                int mp_id = service_data["MpID"];
                auto st_value = service_data.value("ServiceTime", 300);
                // Match Python validation: isinstance(st, int) and st >= 0 else 300
                int service_time = (st_value >= 0) ? st_value : 300;
                courier.service_times[mp_id] = service_time;
            }
            
            couriers.push_back(courier);
            count++;
        }
        
        cout << "Loaded " << couriers.size() << " couriers" << endl;
        return true;
    }
    
    bool connect_database(const string& db_path) {
        int rc = sqlite3_open_v2(db_path.c_str(), &db, SQLITE_OPEN_READONLY, nullptr);
        if (rc != SQLITE_OK) {
            cerr << "Cannot open database: " << sqlite3_errmsg(db) << endl;
            return false;
        }
        
        // Set pragmas for maximum performance
        sqlite3_exec(db, "PRAGMA journal_mode=OFF", nullptr, nullptr, nullptr);
        sqlite3_exec(db, "PRAGMA synchronous=OFF", nullptr, nullptr, nullptr);
        sqlite3_exec(db, "PRAGMA temp_store=MEMORY", nullptr, nullptr, nullptr);
        sqlite3_exec(db, "PRAGMA cache_size=-1048576", nullptr, nullptr, nullptr); // 1GB cache
        sqlite3_exec(db, "PRAGMA query_only=ON", nullptr, nullptr, nullptr);
        sqlite3_exec(db, "PRAGMA mmap_size=268435456", nullptr, nullptr, nullptr); // 256MB mmap
        
        // Prepare frequently used statements
        const char* direct_query = "SELECT d FROM dists WHERE f = ? AND t = ? LIMIT 1";
        const char* reverse_query = "SELECT d FROM dists WHERE f = ? AND t = ? LIMIT 1";
        
        if (sqlite3_prepare_v2(db, direct_query, -1, &stmt_direct_lookup, nullptr) != SQLITE_OK ||
            sqlite3_prepare_v2(db, reverse_query, -1, &stmt_reverse_lookup, nullptr) != SQLITE_OK) {
            cerr << "Failed to prepare statements" << endl;
            return false;
        }
        
        cout << "Connected to database with optimizations" << endl;
        return true;
    }
    
    json solve() {
        cout << "Preloading warehouse edges..." << endl;
        preload_warehouse_edges();
        cout << "Warehouse edges: out=" << d0_to.size() << ", in=" << d_from0.size() << endl;
        
        // Group orders by micro-polygons
        cout << "Grouping orders by micro-polygons..." << endl;
        unordered_map<int, vector<int>> mp_orders;
        for (auto& [order_id, order] : orders) {
            mp_orders[order.mp_id].push_back(order_id);
        }
        cout << "Created " << mp_orders.size() << " micro-polygons" << endl;
        
        // Create optimized sequences for each micro-polygon
        cout << "Optimizing sequences within polygons..." << endl;
        unordered_map<int, vector<int>> mp_sequences;
        for (auto& [mp_id, order_list] : mp_orders) {
            mp_sequences[mp_id] = nearest_neighbor_sequence(order_list);
        }
        
        // Initialize courier routes and times
        unordered_map<int, vector<int>> courier_routes;
        unordered_map<int, int> courier_times;
        unordered_map<int, int> courier_last_node;
        
        for (auto& courier : couriers) {
            courier_routes[courier.id] = {};
            courier_times[courier.id] = 0;
            courier_last_node[courier.id] = WAREHOUSE_ID;
        }
        
        // Sort micro-polygons by size (largest first) - opposite of Python baseline
        vector<pair<int, vector<int>>> sorted_mps;
        for (auto& [mp_id, sequence] : mp_sequences) {
            sorted_mps.push_back({mp_id, sequence});
        }
        sort(sorted_mps.begin(), sorted_mps.end(),
             [](const auto& a, const auto& b) { return a.second.size() > b.second.size(); });
        
        // Greedy assignment
        cout << "Performing greedy assignment..." << endl;
        vector<int> unassigned_mps;
        
        for (auto& [mp_id, sequence] : sorted_mps) {
            if (sequence.empty()) continue;
            
            int internal_cost = calculate_internal_cost(sequence);
            
            int best_courier = -1;
            int best_total_time = INT_MAX;
            
            for (auto& courier : couriers) {
                int base_time = courier_times[courier.id];
                int additional_time = 0;
                
                if (!courier_routes[courier.id].empty()) {
                    // Remove return to warehouse, add connection to first order, add sequence, add return
                    additional_time -= safe_distance(courier_last_node[courier.id], WAREHOUSE_ID);
                    additional_time += safe_distance(courier_last_node[courier.id], sequence[0]);
                    additional_time += internal_cost;
                    additional_time += safe_distance(sequence.back(), WAREHOUSE_ID);
                } else {
                    // Start from warehouse
                    additional_time += safe_distance(WAREHOUSE_ID, sequence[0]);
                    additional_time += internal_cost;
                    additional_time += safe_distance(sequence.back(), WAREHOUSE_ID);
                }
                
                additional_time += calculate_service_time(courier.id, sequence);
                
                int total_time = base_time + additional_time;
                if (total_time <= MAX_WORK_TIME && total_time < best_total_time) {
                    best_total_time = total_time;
                    best_courier = courier.id;
                }
            }
            
            if (best_courier != -1) {
                courier_routes[best_courier].insert(courier_routes[best_courier].end(),
                                                   sequence.begin(), sequence.end());
                courier_times[best_courier] = best_total_time;
                courier_last_node[best_courier] = sequence.back();
            } else {
                unassigned_mps.push_back(mp_id);
            }
        }
        
        // Count results with proper debugging
        unordered_set<int> assigned_order_set;
        int assigned_orders = 0;
        for (auto& [courier_id, route] : courier_routes) {
            assigned_orders += route.size();
            for (int order_id : route) {
                assigned_order_set.insert(order_id);
            }
        }
        
        int unassigned_orders = orders.size() - assigned_order_set.size();
        
        // Debug: Find missing orders
        if (unassigned_orders > 0) {
            cout << "Missing orders: ";
            int count = 0;
            for (auto& [order_id, order] : orders) {
                if (assigned_order_set.find(order_id) == assigned_order_set.end()) {
                    cout << order_id << " ";
                    if (++count > 5) { cout << "..."; break; }
                }
            }
            cout << endl;
        }
        
        cout << "Assigned orders: " << assigned_orders << "/" << orders.size() << endl;
        cout << "Unassigned orders: " << unassigned_orders << endl;
        cout << "Unassigned micro-polygons: " << unassigned_mps.size() << endl;
        
        // Calculate final scores
        vector<int> route_times;
        for (auto& courier : couriers) {
            if (!courier_routes[courier.id].empty()) {
                int time = calculate_route_time(courier.id, courier_routes[courier.id]);
                route_times.push_back(time);
            }
        }
        
        int total_work_time = 0;
        for (int time : route_times) {
            total_work_time += time;
        }
        
        int penalty = unassigned_orders * PENALTY;
        int final_score = total_work_time + penalty;
        
        cout << "Total work time: " << total_work_time << "s" << endl;
        cout << "Penalty: " << penalty << "s" << endl;
        cout << "Final score: " << final_score << "s" << endl;
        
        if (!route_times.empty()) {
            cout << "Min route time: " << *min_element(route_times.begin(), route_times.end()) << "s" << endl;
            cout << "Max route time: " << *max_element(route_times.begin(), route_times.end()) << "s" << endl;
            cout << "Avg route time: " << total_work_time / route_times.size() << "s" << endl;
        }
        
        // Build solution JSON
        json solution;
        solution["routes"] = json::array();
        
        for (auto& courier : couriers) {
            if (!courier_routes[courier.id].empty()) {
                json route;
                route["courier_id"] = courier.id;
                route["route"] = json::array();
                
                route["route"].push_back(WAREHOUSE_ID);
                for (int order_id : courier_routes[courier.id]) {
                    route["route"].push_back(order_id);
                }
                route["route"].push_back(WAREHOUSE_ID);
                
                solution["routes"].push_back(route);
            }
        }
        
        return solution;
    }
    
    ~VRPSolver() {
        if (stmt_direct_lookup) sqlite3_finalize(stmt_direct_lookup);
        if (stmt_reverse_lookup) sqlite3_finalize(stmt_reverse_lookup);
        if (db) sqlite3_close(db);
    }
};

int main(int argc, char* argv[]) {
    if (argc != 5) {
        cerr << "Usage: " << argv[0] << " <orders.json> <couriers.json> <durations.db> <output.json>" << endl;
        return 1;
    }
    
    string orders_file = argv[1];
    string couriers_file = argv[2];
    string db_file = argv[3];
    string output_file = argv[4];
    
    auto start_time = chrono::high_resolution_clock::now();
    
    VRPSolver solver;
    
    if (!solver.load_orders(orders_file)) {
        cerr << "Failed to load orders" << endl;
        return 1;
    }
    
    if (!solver.load_couriers(couriers_file)) {
        cerr << "Failed to load couriers" << endl;
        return 1;
    }
    
    if (!solver.connect_database(db_file)) {
        cerr << "Failed to connect to database" << endl;
        return 1;
    }
    
    cout << "Starting VRP solving..." << endl;
    json solution = solver.solve();
    
    ofstream output(output_file);
    output << solution.dump(2) << endl;
    output.close();
    
    auto end_time = chrono::high_resolution_clock::now();
    auto duration = chrono::duration_cast<chrono::seconds>(end_time - start_time);
    
    cout << "Solution saved to " << output_file << endl;
    cout << "Total execution time: " << duration.count() << " seconds" << endl;
    
    return 0;
}