#include "alns_core.hpp"
#include "vrp_core.hpp"
#include "mp_state.hpp"
#include "mp_operators.hpp"
#include <iostream>
#include <cstdlib>
#include <cstring>

using namespace alns_min;

static std::string get_env_or(const char* name, const char* fallback) {
    const char* v = std::getenv(name);
    return v && *v ? std::string(v) : std::string(fallback);
}

static void set_from_env_if_empty(std::string& dst, const char* env_name, const char* fallback) {
    if (!dst.empty()) return;
    dst = get_env_or(env_name, fallback);
}

static void set_arg(std::string& dst, const char* val) {
    if (val) dst = val;
}

int main(int argc, char* argv[]) {
    // Defaults (overridable by CLI flags first, then env vars)
    std::string order_dist_path;
    std::string service_time_path;
    std::string mp_dist_path; // optional
    std::string mp_orders_path;
    std::string initial_routes_path;
    std::string out_routes_path;

    // CLI parse: --key value or --key=value
    auto parse_kv = [&](const char* arg, const char* key, std::string& target) {
        const size_t key_len = std::strlen(key);
        if (std::strncmp(arg, key, key_len) == 0) {
            if (arg[key_len] == '=' && arg[key_len + 1] != '\0') {
                target = std::string(arg + key_len + 1);
                return true;
            }
        }
        return false;
    };

    for (int i = 1; i < argc; ++i) {
        const char* a = argv[i];
        if (parse_kv(a, "--order-dist", order_dist_path)) continue;
        if (parse_kv(a, "--service-time", service_time_path)) continue;
        if (parse_kv(a, "--mp-dist", mp_dist_path)) continue;
        if (parse_kv(a, "--mp-orders", mp_orders_path)) continue;
        if (parse_kv(a, "--initial-routes", initial_routes_path)) continue;
        if (parse_kv(a, "--out-routes", out_routes_path)) continue;

        if (std::strcmp(a, "--order-dist") == 0 && i + 1 < argc) { set_arg(order_dist_path, argv[++i]); continue; }
        if (std::strcmp(a, "--service-time") == 0 && i + 1 < argc) { set_arg(service_time_path, argv[++i]); continue; }
        if (std::strcmp(a, "--mp-dist") == 0 && i + 1 < argc) { set_arg(mp_dist_path, argv[++i]); continue; }
        if (std::strcmp(a, "--mp-orders") == 0 && i + 1 < argc) { set_arg(mp_orders_path, argv[++i]); continue; }
        if (std::strcmp(a, "--initial-routes") == 0 && i + 1 < argc) { set_arg(initial_routes_path, argv[++i]); continue; }
        if (std::strcmp(a, "--out-routes") == 0 && i + 1 < argc) { set_arg(out_routes_path, argv[++i]); continue; }
    }

    // Env fallbacks
    set_from_env_if_empty(order_dist_path, "ORDER_DIST", "data/processed/order_distances.bin");
    set_from_env_if_empty(service_time_path, "SERVICE_TIME", "data/processed/service_time_matrix.txt");
    set_from_env_if_empty(mp_dist_path, "MP_DIST", "data/processed/mp_dist_min.bin");
    set_from_env_if_empty(mp_orders_path, "MP_ORDERS", "data/processed/micropolygon_orders.txt");
    set_from_env_if_empty(initial_routes_path, "INITIAL_ROUTES", "data/processed/initial_routes.txt");
    set_from_env_if_empty(out_routes_path, "OUT_ROUTES", "data/processed/optimized_routes.txt");

    // Load precomputed matrices
    Int32Matrix order_dist;
    Int32Matrix service_mp;
    Int32Matrix mp_dist; // micropolygon distance (e.g., average)
    try {
        order_dist.load_binary(order_dist_path.c_str());
        service_mp.load_text(service_time_path.c_str());
        // optional: micropolygon distance, used for cluster insertion
        try {
            if (!mp_dist_path.empty()) mp_dist.load_binary(mp_dist_path.c_str());
        } catch (...) {
            // if not present, rows/cols remain 0 and cluster operator will fallback
        }
    } catch (const std::exception& e) {
        std::cerr << "Matrix load error: " << e.what() << "\n";
        return 1;
    }

    const int K = service_mp.rows; // number of couriers
    const int M = service_mp.cols; // number of micropolygons

    // Load micropolygon->order indices from text
    std::vector<std::vector<int> > mp_orders;
    {
        std::ifstream f(mp_orders_path.c_str());
        std::string line;
        while (std::getline(f, line)) {
            std::istringstream iss(line);
            std::vector<int> lst; int x; while (iss >> x) lst.push_back(x);
            mp_orders.push_back(std::move(lst));
        }
    }

    // Try to load initial routes from precomputed solution; otherwise build greedily
    MPState init;
    init.dist = &order_dist;
    init.service = &service_mp;
    init.mp_dist = &mp_dist;
    init.mp_orders = &mp_orders;
    init.travel_time_limit = 43200;
    init.routes.assign(K, {});
    const int N_orders = static_cast<int>(order_dist.rows) - 1; // node 0 is warehouse
    init.order_to_mp.assign(N_orders, 0);
    init.mp_owner.assign(M, -1);

    // attempt to load pre-exported initial routes
    {
        auto loaded = load_initial_routes_txt(initial_routes_path.c_str(), K);
        bool any = false;
        for (int k = 0; k < K; ++k) if (!loaded[k].empty()) { any = true; break; }
        if (any) {
            init.routes = std::move(loaded);
            // Derive mp_owner and order_to_mp from mp_orders mapping
            for (int mp = 0; mp < M && mp < (int)mp_orders.size(); ++mp) {
                for (int k = 0; k < K; ++k) {
                    for (int ord : init.routes[k]) {
                        if (ord >= 0 && ord < N_orders) {
                            // assign order->mp if present in list
                            // a bit slow but OK for initialization; optionally build reverse index
                            // check membership
                            // to speed up, we skip explicit check and set mapping in bulk later
                        }
                    }
                }
            }
            // bulk fill order_to_mp by scanning mp_orders
            for (int mp = 0; mp < M && mp < (int)mp_orders.size(); ++mp) {
                for (int ord : mp_orders[mp]) {
                    if (ord >= 0 && ord < N_orders) init.order_to_mp[ord] = mp;
                }
            }
            // set mp_owner by seeing which courier has any order of that mp
            for (int k = 0; k < K; ++k) {
                for (int ord : init.routes[k]) {
                    if (ord >= 0 && ord < N_orders) init.mp_owner[init.order_to_mp[ord]] = k;
                }
            }
        }
    }
    std::cout << "Unassigned micropolygons: " << init.unassigned_mps.size() << std::endl;
    if (!init.unassigned_mps.empty()) for (int mp = 0; mp < M && mp < static_cast<int>(mp_orders.size()); ++mp) {
        const auto& orders = mp_orders[mp];
        if (orders.empty()) continue;

        // First pass: choose courier with minimal feasible total insertion delta under time limit
        long long best_total = std::numeric_limits<long long>::max();
        int best_k = -1;
        std::vector<int> best_positions;
        for (int k = 0; k < K; ++k) {
            std::vector<int> positions;
            std::vector<int> temp_r = init.routes[k];
            long long total_delta = 0;
            bool feasible = true;
            for (int ord : orders) {
                if (ord < 0 || ord >= N_orders) continue;
                init.order_to_mp[ord] = mp;
                long long best_delta = std::numeric_limits<long long>::max();
                int best_pos = -1;
                for (int pos = 0; pos <= (int)temp_r.size(); ++pos) {
                    long long delta = insert_delta_order(order_dist, temp_r, pos, ord) + service_mp.get(k, mp);
                    long long new_cost = compute_route_cost(order_dist, service_mp, k, temp_r, init.order_to_mp) + delta;
                    if (new_cost <= init.travel_time_limit && delta < best_delta) { best_delta = delta; best_pos = pos; }
                }
                if (best_pos < 0) { feasible = false; break; }
                total_delta += best_delta;
                temp_r.insert(temp_r.begin() + best_pos, ord);
                positions.push_back(best_pos);
            }
            if (feasible && total_delta < best_total) { best_total = total_delta; best_k = k; best_positions = positions; }
        }

        // Apply if feasible; otherwise keep polygon unassigned for now
        if (best_k >= 0) {
            init.mp_owner[mp] = best_k;
            // std::cout << "Assigning micropolygon " << mp << " to courier " << best_k << std::endl;
            auto& r = init.routes[best_k];
            for (int i = 0; i < (int)orders.size(); ++i) {
                int ord = orders[i];
                if (ord < 0 || ord >= N_orders) continue;
                init.order_to_mp[ord] = mp;
                int pos = best_positions[i];
                if (pos < 0 || pos > (int)r.size()) pos = (int)r.size();
                r.insert(r.begin() + pos, ord);
            }
        } else {
            init.unassigned_mps.push_back(mp);
        }
    }
    int couriers_with_orders = 0;
    for (const auto& r : init.routes) { if (!r.empty()) ++couriers_with_orders; }
    std::cout << "Couriers with >0 orders: " << couriers_with_orders << std::endl;
    std::cout << "Unassigned micropolygons: " << init.unassigned_mps.size() << std::endl;
    // Operators (moved to mp_operators.hpp)
    ALNS<MPState> solver(321);
    solver.add_destroy_operator(destroy_remove_random_mp(M));
    // solver.add_destroy_operator(destroy_remove_random_mps(2));
    // solver.add_destroy_operator(destroy_clear_courier());
    solver.add_destroy_operator(destroy_remove_worst_mp());
    solver.add_destroy_operator(destroy_remove_random_related(/*N_current=*/1, /*M_other=*/2));
    solver.add_repair_operator(repair_owner_greedy());
    solver.add_repair_operator(repair_regret());
    solver.add_repair_operator(repair_cluster_k(2));
    solver.add_repair_operator(repair_cluster_k(3));
    solver.add_repair_operator(repair_cluster_k(4));

    AlphaUCBConfig cfg;
    cfg.num_destroy = 3;
    cfg.num_repair = 5;
    cfg.destroy_names = {"remove_random_mp", "remove_worst_mp", "remove_random_related(1,2)"};
    cfg.repair_names = {"owner_greedy", "regret", "cluster_k2", "cluster_k3", "cluster_k4"};
    cfg.alpha = 0.05;
    AlphaUCB<MPState> selector(cfg);
    HillClimbing<MPState> accept;
    //SimulatedAnnealing<MPState> accept(1000, 0.99, 1e-9);

    auto res = solver.iterate(init, selector, accept, 5000, /*log_each_iteration=*/true);
    std::cout << "Initial obj: " << init.objective() << "\n";
    std::cout << "Best obj:    " << res.best.objective() << "\n";
    // Save final best routes to text for post-processing
    save_routes_txt(out_routes_path.c_str(), res.best.routes);

    return 0;
}




