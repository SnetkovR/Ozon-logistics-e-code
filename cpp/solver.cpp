#include "alns_core.hpp"
#include "vrp_core.hpp"
#include <iostream>
#include <cstdlib>
#include <cstring>
#include <future>
#include <vector>
#include <algorithm>

using namespace alns_min;

struct MPState : VRPState
{
    // Expose objective from VRPState
};

static std::string get_env_or(const char *name, const char *fallback)
{
    const char *v = std::getenv(name);
    return v && *v ? std::string(v) : std::string(fallback);
}

static void set_from_env_if_empty(std::string &dst, const char *env_name, const char *fallback)
{
    if (!dst.empty())
        return;
    dst = get_env_or(env_name, fallback);
}

static void set_arg(std::string &dst, const char *val)
{
    if (val)
        dst = val;
}

int main(int argc, char *argv[])
{
    // Defaults (overridable by CLI flags first, then env vars)
    std::string order_dist_path;
    std::string service_time_path;
    std::string mp_dist_path; // optional
    std::string mp_orders_path;
    std::string initial_routes_path;
    std::string out_routes_path;
    unsigned int seed = 321; // default seed

    // CLI parse: --key value or --key=value
    auto parse_kv = [&](const char *arg, const char *key, std::string &target)
    {
        const size_t key_len = std::strlen(key);
        if (std::strncmp(arg, key, key_len) == 0)
        {
            if (arg[key_len] == '=' && arg[key_len + 1] != '\0')
            {
                target = std::string(arg + key_len + 1);
                return true;
            }
        }
        return false;
    };

    for (int i = 1; i < argc; ++i)
    {
        const char *a = argv[i];
        if (parse_kv(a, "--order-dist", order_dist_path))
            continue;
        if (parse_kv(a, "--service-time", service_time_path))
            continue;
        if (parse_kv(a, "--mp-dist", mp_dist_path))
            continue;
        if (parse_kv(a, "--mp-orders", mp_orders_path))
            continue;
        if (parse_kv(a, "--initial-routes", initial_routes_path))
            continue;
        if (parse_kv(a, "--out-routes", out_routes_path))
            continue;

        if (std::strcmp(a, "--order-dist") == 0 && i + 1 < argc)
        {
            set_arg(order_dist_path, argv[++i]);
            continue;
        }
        if (std::strcmp(a, "--service-time") == 0 && i + 1 < argc)
        {
            set_arg(service_time_path, argv[++i]);
            continue;
        }
        if (std::strcmp(a, "--mp-dist") == 0 && i + 1 < argc)
        {
            set_arg(mp_dist_path, argv[++i]);
            continue;
        }
        if (std::strcmp(a, "--mp-orders") == 0 && i + 1 < argc)
        {
            set_arg(mp_orders_path, argv[++i]);
            continue;
        }
        if (std::strcmp(a, "--initial-routes") == 0 && i + 1 < argc)
        {
            set_arg(initial_routes_path, argv[++i]);
            continue;
        }
        if (std::strcmp(a, "--out-routes") == 0 && i + 1 < argc)
        {
            set_arg(out_routes_path, argv[++i]);
            continue;
        }
        if (std::strcmp(a, "--seed") == 0 && i + 1 < argc)
        {
            seed = std::stoul(argv[++i]);
            continue;
        }
    }

    // Env fallbacks
    set_from_env_if_empty(order_dist_path, "ORDER_DIST", "data/processed/order_distances.bin");
    set_from_env_if_empty(service_time_path, "SERVICE_TIME", "data/processed/service_time_matrix.txt");
    set_from_env_if_empty(mp_dist_path, "MP_DIST", "data/processed/mp_dist_avg.bin");
    set_from_env_if_empty(mp_orders_path, "MP_ORDERS", "data/processed/micropolygon_orders.txt");
    set_from_env_if_empty(initial_routes_path, "INITIAL_ROUTES", "data/processed/initial_routes.txt");
    set_from_env_if_empty(out_routes_path, "OUT_ROUTES", "data/processed/optimized_routes.txt");

    // Load precomputed matrices
    Int32Matrix order_dist;
    Int32Matrix service_mp;
    Int32Matrix mp_dist; // micropolygon distance (e.g., average)
    try
    {
        order_dist.load_binary(order_dist_path.c_str());
        service_mp.load_text(service_time_path.c_str());
        // optional: micropolygon distance, used for cluster insertion
        try
        {
            if (!mp_dist_path.empty())
                mp_dist.load_binary(mp_dist_path.c_str());
        }
        catch (...)
        {
            // if not present, rows/cols remain 0 and cluster operator will fallback
        }
    }
    catch (const std::exception &e)
    {
        std::cerr << "Matrix load error: " << e.what() << "\n";
        return 1;
    }

    const int K = service_mp.rows; // number of couriers
    const int M = service_mp.cols; // number of micropolygons

    // Load micropolygon->order indices from text
    std::vector<std::vector<int>> mp_orders;
    {
        std::ifstream f(mp_orders_path.c_str());
        std::string line;
        while (std::getline(f, line))
        {
            std::istringstream iss(line);
            std::vector<int> lst;
            int x;
            while (iss >> x)
                lst.push_back(x);
            mp_orders.push_back(std::move(lst));
        }
    }

    // Try to load initial routes from precomputed solution; otherwise build greedily
    MPState init;
    init.dist = &order_dist;
    init.service = &service_mp;
    init.travel_time_limit = 43200;
    
    // Детерминированная инициализация всех структур
    init.routes.clear();
    init.routes.reserve(K);
    for (int i = 0; i < K; ++i) {
        init.routes.emplace_back();
    }
    
    const int N_orders = static_cast<int>(order_dist.rows) - 1; // node 0 is warehouse
    init.order_to_mp.clear();
    init.order_to_mp.resize(N_orders, 0);
    init.mp_owner.clear();
    init.mp_owner.resize(M, -1);
    init.unassigned_mps.clear();

    // attempt to load pre-exported initial routes
    {
        auto loaded = load_initial_routes_txt(initial_routes_path.c_str(), K);
        bool any = false;
        for (int k = 0; k < K; ++k)
            if (!loaded[k].empty())
            {
                any = true;
                break;
            }
        if (any)
        {
            init.routes = std::move(loaded);
            // Derive mp_owner and order_to_mp from mp_orders mapping
            for (int mp = 0; mp < M && mp < (int)mp_orders.size(); ++mp)
            {
                for (int k = 0; k < K; ++k)
                {
                    for (int ord : init.routes[k])
                    {
                        if (ord >= 0 && ord < N_orders)
                        {
                            // assign order->mp if present in list
                            // a bit slow but OK for initialization; optionally build reverse index
                            // check membership
                            // to speed up, we skip explicit check and set mapping in bulk later
                        }
                    }
                }
            }
            // bulk fill order_to_mp by scanning mp_orders
            for (int mp = 0; mp < M && mp < (int)mp_orders.size(); ++mp)
            {
                for (int ord : mp_orders[mp])
                {
                    if (ord >= 0 && ord < N_orders)
                        init.order_to_mp[ord] = mp;
                }
            }
            // set mp_owner by seeing which courier has any order of that mp
            for (int k = 0; k < K; ++k)
            {
                for (int ord : init.routes[k])
                {
                    if (ord >= 0 && ord < N_orders)
                        init.mp_owner[init.order_to_mp[ord]] = k;
                }
            }
        }
    }
    std::cout << "Unassigned micropolygons: " << init.unassigned_mps.size() << std::endl;
    if (!init.unassigned_mps.empty())
        for (int mp = 0; mp < M && mp < static_cast<int>(mp_orders.size()); ++mp)
        {
            const auto &orders = mp_orders[mp];
            if (orders.empty())
                continue;

            // First pass: choose courier with minimal feasible total insertion delta under time limit
            long long best_total = std::numeric_limits<long long>::max();
            int best_k = -1;
            std::vector<int> best_positions;
            for (int k = 0; k < K; ++k)
            {
                std::vector<int> positions;
                std::vector<int> temp_r = init.routes[k];
                long long total_delta = 0;
                bool feasible = true;
                for (int ord : orders)
                {
                    if (ord < 0 || ord >= N_orders)
                        continue;
                    init.order_to_mp[ord] = mp;
                    long long best_delta = std::numeric_limits<long long>::max();
                    int best_pos = -1;
                    for (int pos = 0; pos <= (int)temp_r.size(); ++pos)
                    {
                        long long delta = insert_delta_order(order_dist, temp_r, pos, ord) + service_mp.get(k, mp);
                        long long new_cost = compute_route_cost(order_dist, service_mp, k, temp_r, init.order_to_mp) + delta;
                        if (new_cost <= init.travel_time_limit && delta < best_delta)
                        {
                            best_delta = delta;
                            best_pos = pos;
                        }
                    }
                    if (best_pos < 0)
                    {
                        feasible = false;
                        break;
                    }
                    total_delta += best_delta;
                    temp_r.insert(temp_r.begin() + best_pos, ord);
                    positions.push_back(best_pos);
                }
                if (feasible && total_delta < best_total)
                {
                    best_total = total_delta;
                    best_k = k;
                    best_positions = positions;
                }
            }

            // Apply if feasible; otherwise keep polygon unassigned for now
            if (best_k >= 0)
            {
                init.mp_owner[mp] = best_k;
                // std::cout << "Assigning micropolygon " << mp << " to courier " << best_k << std::endl;
                auto &r = init.routes[best_k];
                for (int i = 0; i < (int)orders.size(); ++i)
                {
                    int ord = orders[i];
                    if (ord < 0 || ord >= N_orders)
                        continue;
                    init.order_to_mp[ord] = mp;
                    int pos = best_positions[i];
                    if (pos < 0 || pos > (int)r.size())
                        pos = (int)r.size();
                    r.insert(r.begin() + pos, ord);
                }
            }
            else
            {
                init.unassigned_mps.push_back(mp);
            }
        }
    int couriers_with_orders = 0;
    for (const auto &r : init.routes)
    {
        if (!r.empty())
            ++couriers_with_orders;
    }
    std::cout << "Couriers with >0 orders: " << couriers_with_orders << std::endl;
    std::cout << "Unassigned micropolygons: " << init.unassigned_mps.size() << std::endl;

    // Operators
    std::mt19937 rng(123);  // Фиксированный seed для воспроизводимости
    
    // Создаем распределения один раз для детерминизма
    std::uniform_int_distribution<int> mpd(0, M - 1);
    std::uniform_int_distribution<size_t> kd(0, K - 1);
    auto destroy_remove_random_mp = [&](const MPState &s, std::mt19937 &rng)
    {
        MPState out = s;
        // pick random micropolygon that exists in any route, remove all its orders from that courier
        int mp = mpd(rng);
        for (int k = 0; k < K; ++k)
        {
            auto &r = out.routes[k];
            if (r.empty())
                continue;
            bool removed_any = false;
            for (int i = static_cast<int>(r.size()) - 1; i >= 0; --i)
            {
                if (out.order_to_mp[r[i]] == mp)
                {
                    r.erase(r.begin() + i);
                    removed_any = true;
                }
            }
            if (removed_any)
            {
                if (std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp) == out.unassigned_mps.end())
                    out.unassigned_mps.push_back(mp);
                break;
            }
        }
        return out;
    };

    // Destroy: completely destroy a random courier route
    auto destroy_clear_courier = [&](const MPState &s, std::mt19937 &rng)
    {
        MPState out = s;
        // choose random courier with non-empty route
        std::vector<int> non_empty;
        for (int k = 0; k < K; ++k)
            if (!out.routes[k].empty())
                non_empty.push_back(k);
        if (non_empty.empty())
            return out;
        // Используем предварительно созданное распределение
        std::uniform_int_distribution<size_t> local_kd(0, non_empty.size() - 1);
        int k = non_empty[local_kd(rng)];
        // collect unique micropolygons on this route
        std::vector<char> seen(M, 0);
        for (int ord : out.routes[k])
        {
            int mp = out.order_to_mp[ord];
            if (mp >= 0 && mp < M)
                seen[mp] = 1;
        }
        for (int mp = 0; mp < M; ++mp)
            if (seen[mp])
            {
                if (std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp) == out.unassigned_mps.end())
                    out.unassigned_mps.push_back(mp);
            }
        out.routes[k].clear();
        return out;
    };

    // Destroy: remove polygon with worst time contribution
    auto destroy_remove_worst_mp = [&](const MPState &s, std::mt19937 &rng)
    {
        MPState out = s;
        long long best_gain = -1;
        int best_k = -1;
        int best_mp = -1;
        std::vector<int> best_new_route;
        for (int k = 0; k < K; ++k)
        {
            const auto &r = out.routes[k];
            if (r.empty())
                continue;
            // collect MPs present in this route
            std::vector<char> seen(M, 0);
            for (int ord : r)
            {
                int mp = out.order_to_mp[ord];
                if (mp >= 0 && mp < M)
                    seen[mp] = 1;
            }
            long long route_cost = compute_route_cost(order_dist, service_mp, k, r, out.order_to_mp);
            for (int mp = 0; mp < M; ++mp)
                if (seen[mp])
                {
                    std::vector<int> r2;
                    r2.reserve(r.size());
                    for (int ord : r)
                        if (out.order_to_mp[ord] != mp)
                            r2.push_back(ord);
                    long long route_cost2 = compute_route_cost(order_dist, service_mp, k, r2, out.order_to_mp);
                    if (route_cost2 == (1LL << 62))
                        continue; // infeasible (shouldn't happen as removal only reduces)
                    long long gain = route_cost - route_cost2;
                    if (gain > best_gain)
                    {
                        best_gain = gain;
                        best_k = k;
                        best_mp = mp;
                        best_new_route = std::move(r2);
                    }
                }
        }
        if (best_k >= 0 && best_mp >= 0)
        {
            out.routes[best_k] = std::move(best_new_route);
            if (std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), best_mp) == out.unassigned_mps.end())
                out.unassigned_mps.push_back(best_mp);
        }
        return out;
    };

    // Destroy factory: remove random micropolygon and related ones by mp distance
    auto remove_random_related = [&](int M_other, int N_current)
    {
        return [&, M_other, N_current](const MPState &s, std::mt19937 &rng)
        {
            MPState out = s;
            if (M <= 0)
                return out;

            // Build list of micropolygons currently present in any route
            std::vector<char> mp_present(M, 0);
            for (const auto &r : out.routes)
            {
                for (int ord : r)
                {
                    int mp = out.order_to_mp[ord];
                    if (mp >= 0 && mp < M)
                        mp_present[mp] = 1;
                }
            }
            std::vector<int> present_list;
            present_list.reserve(M);
            for (int mp = 0; mp < M; ++mp)
                if (mp_present[mp])
                    present_list.push_back(mp);
            if (present_list.empty())
                return out;

            // Pick random seed micropolygon from those present
            std::uniform_int_distribution<size_t> ud(0, present_list.size() - 1);
            int seed_mp = present_list[ud(rng)];

            // Determine owner courier of seed
            int owner = -1;
            if (seed_mp >= 0 && seed_mp < (int)out.mp_owner.size())
                owner = out.mp_owner[seed_mp];
            if (owner < 0 || owner >= K)
            {
                // Fallback: find courier containing any order of seed_mp
                for (int k = 0; k < K && owner < 0; ++k)
                {
                    for (int ord : out.routes[k])
                    {
                        if (out.order_to_mp[ord] == seed_mp)
                        {
                            owner = k;
                            break;
                        }
                    }
                }
                if (owner < 0)
                    return out; // cannot locate owner, bail out
            }

            auto mp_distance = [&](int a, int b) -> int32_t
            {
                if (mp_dist.rows == M && mp_dist.cols == M)
                    return mp_dist.get(a, b);
                // Fallback: arbitrary order by id
                return std::abs(a - b);
            };

            // Collect unique mps on owner's route (excluding seed)
            std::vector<char> on_owner(M, 0);
            for (int ord : out.routes[owner])
            {
                int mp = out.order_to_mp[ord];
                if (mp >= 0 && mp < M)
                    on_owner[mp] = 1;
            }
            on_owner[seed_mp] = 0;
            std::vector<int> owner_mps;
            for (int mp = 0; mp < M; ++mp)
                if (on_owner[mp])
                    owner_mps.push_back(mp);
            std::sort(owner_mps.begin(), owner_mps.end(), [&](int a, int b)
                      { return mp_distance(seed_mp, a) < mp_distance(seed_mp, b); });

            // Collect unique mps on other couriers (excluding seed and those already counted)
            std::vector<char> on_others(M, 0);
            for (int k = 0; k < K; ++k)
                if (k != owner)
                {
                    for (int ord : out.routes[k])
                    {
                        int mp = out.order_to_mp[ord];
                        if (mp >= 0 && mp < M)
                            on_others[mp] = 1;
                    }
                }
            on_others[seed_mp] = 0;
            for (int mp : owner_mps)
                on_others[mp] = on_others[mp] ? 1 : 0; // keep; will exclude via set later
            std::vector<int> other_mps;
            for (int mp = 0; mp < M; ++mp)
                if (on_others[mp] && !on_owner[mp])
                    other_mps.push_back(mp);
            std::sort(other_mps.begin(), other_mps.end(), [&](int a, int b)
                      { return mp_distance(seed_mp, a) < mp_distance(seed_mp, b); });

            // Choose targets
            std::vector<int> to_remove;
            to_remove.push_back(seed_mp);
            int take_curr = std::min(N_current, (int)owner_mps.size());
            int take_other = std::min(M_other, (int)other_mps.size());
            for (int i = 0; i < take_curr; ++i)
                to_remove.push_back(owner_mps[i]);
            for (int i = 0; i < take_other; ++i)
                to_remove.push_back(other_mps[i]);

            // Remove all orders of selected micropolygons from their routes
            for (int mp : to_remove)
            {
                bool already_unassigned = std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp) != out.unassigned_mps.end();
                for (int k = 0; k < K; ++k)
                {
                    auto &r = out.routes[k];
                    if (r.empty())
                        continue;
                    for (int i = static_cast<int>(r.size()) - 1; i >= 0; --i)
                    {
                        if (out.order_to_mp[r[i]] == mp)
                            r.erase(r.begin() + i);
                    }
                }
                if (!already_unassigned)
                    out.unassigned_mps.push_back(mp);
            }

            return out;
        };
    };

    // Helper: compute greedy insertion plan for all orders of mp into courier k
    // Optimized version with cached route costs
    auto plan_insert_mp_into_courier = [&](const MPState &s, int mp, int k,
                                           std::vector<int> &positions_out) -> std::pair<bool, long long>
    {
        const auto &orders = (mp < (int)mp_orders.size()) ? mp_orders[mp] : std::vector<int>{};
        positions_out.clear();
        if (orders.empty())
            return {false, 0};

        std::vector<int> temp_r = s.routes[k];
        long long current_cost = compute_route_cost(order_dist, service_mp, k, temp_r, s.order_to_mp);
        long long total_delta = 0;

        for (int ord : orders)
        {
            long long best_delta = std::numeric_limits<long long>::max();
            int best_pos = -1;

            for (int pos = 0; pos <= (int)temp_r.size(); ++pos)
            {
                long long delta = insert_delta_order(order_dist, temp_r, pos, ord) + service_mp.get(k, mp);
                long long new_cost = current_cost + delta;

                if (new_cost <= s.travel_time_limit && delta < best_delta)
                {
                    best_delta = delta;
                    best_pos = pos;
                }
            }

            if (best_pos < 0)
                return {false, 0};
            total_delta += best_delta;
            current_cost += best_delta;
            temp_r.insert(temp_r.begin() + best_pos, ord);
            positions_out.push_back(best_pos);
        }
        return {true, total_delta};
    };

    auto repair_owner_greedy = [&](const MPState &s, std::mt19937 &rng)
    {
        MPState out = s;
        std::shuffle(out.unassigned_mps.begin(), out.unassigned_mps.end(), rng);
        for (int mp : out.unassigned_mps)
        {
            const auto &orders = (mp < (int)mp_orders.size()) ? mp_orders[mp] : std::vector<int>{};
            if (orders.empty())
                continue;
            int owner = (mp >= 0 && mp < (int)out.mp_owner.size()) ? out.mp_owner[mp] : -1;
            if (owner < 0)
            {
                // If polygon had no owner (shouldn't happen post-initialization), pick by minimal service time
                long long best_cost = std::numeric_limits<long long>::max();
                int chosen = 0;
                for (int k = 0; k < K; ++k)
                {
                    long long sum = (long long)service_mp.get(k, mp) * (long long)orders.size();
                    if (sum < best_cost)
                    {
                        best_cost = sum;
                        chosen = k;
                    }
                }
                owner = chosen;
                out.mp_owner[mp] = owner;
            }

            auto &r = out.routes[owner];
            std::vector<int> positions;
            std::vector<int> temp_r = r;
            bool feasible = true;
            for (int ord : orders)
            {
                long long best_delta = std::numeric_limits<long long>::max();
                int best_pos = -1;
                for (int pos = 0; pos <= (int)temp_r.size(); ++pos)
                {
                    long long delta = insert_delta_order(order_dist, temp_r, pos, ord) + service_mp.get(owner, mp);
                    long long new_cost = compute_route_cost(order_dist, service_mp, owner, temp_r, out.order_to_mp) + delta;
                    if (new_cost <= out.travel_time_limit && delta < best_delta)
                    {
                        best_delta = delta;
                        best_pos = pos;
                    }
                }
                if (best_pos < 0)
                {
                    feasible = false;
                    break;
                }
                temp_r.insert(temp_r.begin() + best_pos, ord);
                positions.push_back(best_pos);
            }
            if (feasible)
            {
                for (size_t idx = 0; idx < orders.size(); ++idx)
                {
                    int ord = orders[idx];
                    int pos = positions[idx];
                    r.insert(r.begin() + pos, ord);
                }
            }
        }
        out.unassigned_mps.clear();
        return out;
    };

    // Repair: regret insertion (max difference between best and 2nd best)
    auto repair_regret = [&](const MPState &s, std::mt19937 &rng)
    {
        MPState out = s;
        if (out.unassigned_mps.empty())
            return out;
        int best_mp = -1;
        int best_k = -1;
        long long best_delta = 0;
        long long best_regret = -1;
        std::vector<int> best_positions;
        for (int mp : out.unassigned_mps)
        {
            // evaluate across couriers
            long long first = std::numeric_limits<long long>::max();
            long long second = std::numeric_limits<long long>::max();
            int first_k = -1;
            std::vector<int> first_positions;
            for (int k = 0; k < K; ++k)
            {
                std::vector<int> positions;
                auto [feas, delta] = plan_insert_mp_into_courier(out, mp, k, positions);
                if (!feas)
                    continue;
                if (delta < first)
                {
                    second = first;
                    first = delta;
                    first_k = k;
                    first_positions = positions;
                }
                else if (delta < second)
                {
                    second = delta;
                }
            }
            if (first_k >= 0)
            {
                long long regret = (second == std::numeric_limits<long long>::max()) ? 0 : (second - first);
                if (regret > best_regret)
                {
                    best_regret = regret;
                    best_mp = mp;
                    best_k = first_k;
                    best_delta = first;
                    best_positions = first_positions;
                }
            }
        }
        if (best_mp >= 0 && best_k >= 0)
        {
            auto &r = out.routes[best_k];
            const auto &orders = mp_orders[best_mp];
            for (size_t i = 0; i < orders.size(); ++i)
            {
                int pos = best_positions[i];
                r.insert(r.begin() + pos, orders[i]);
            }
            out.mp_owner[best_mp] = best_k;
            // remove from unassigned
            out.unassigned_mps.erase(std::remove(out.unassigned_mps.begin(), out.unassigned_mps.end(), best_mp), out.unassigned_mps.end());
        }
        return out;
    };

    // Factory: Repair cluster insertion - insert K nearest micropolygons to a random seed
    auto make_repair_cluster = [&](int cluster_size)
    {
        return [&, cluster_size](const MPState &s, std::mt19937 &rng)
        {
            MPState out = s;
            if (out.unassigned_mps.empty() || cluster_size <= 0)
                return out;
            std::uniform_int_distribution<size_t> ud(0, out.unassigned_mps.size() - 1);
            int seed = out.unassigned_mps[ud(rng)];
            // build candidate list: seed + K-1 nearest by mp_dist (fallback: arbitrary order)
            std::vector<int> cluster;
            cluster.push_back(seed);
            if (cluster_size > 1)
            {
                std::vector<int> candidates;
                candidates.reserve(out.unassigned_mps.size());
                for (int mp : out.unassigned_mps)
                    if (mp != seed)
                        candidates.push_back(mp);
                if (mp_dist.rows == M && mp_dist.cols == M)
                {
                    std::sort(candidates.begin(), candidates.end(), [&](int a, int b)
                              { return mp_dist.get(seed, a) < mp_dist.get(seed, b); });
                }
                for (int i = 0; i < cluster_size - 1 && i < (int)candidates.size(); ++i)
                    cluster.push_back(candidates[i]);
            }
            // attempt to insert each mp independently into best courier
            for (int mp : cluster)
            {
                int best_k = -1;
                long long best_delta = std::numeric_limits<long long>::max();
                std::vector<int> best_pos;
                for (int k = 0; k < K; ++k)
                {
                    std::vector<int> positions;
                    auto [feas, delta] = plan_insert_mp_into_courier(out, mp, k, positions);
                    if (feas && delta < best_delta)
                    {
                        best_delta = delta;
                        best_k = k;
                        best_pos = positions;
                    }
                }
                if (best_k >= 0)
                {
                    auto &r = out.routes[best_k];
                    const auto &orders = mp_orders[mp];
                    for (size_t i = 0; i < orders.size(); ++i)
                    {
                        r.insert(r.begin() + best_pos[i], orders[i]);
                    }
                    out.mp_owner[mp] = best_k;
                    out.unassigned_mps.erase(std::remove(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp), out.unassigned_mps.end());
                }
            }
            return out;
        };
    };

    ALNS<MPState> solver(123);  // Тот же seed что и для операторов
    // Destroy operators
    solver.add_destroy_operator(destroy_remove_random_mp);
    // solver.add_destroy_operator(destroy_clear_courier);
    solver.add_destroy_operator(destroy_remove_worst_mp);
    solver.add_destroy_operator(remove_random_related(1, 2));
    solver.add_destroy_operator(remove_random_related(1, 3));
    solver.add_destroy_operator(remove_random_related(1, 4));
    solver.add_destroy_operator(remove_random_related(2, 2));
    // Repair operators
    solver.add_repair_operator(repair_owner_greedy);
    solver.add_repair_operator(repair_regret);
    solver.add_repair_operator(make_repair_cluster(2));
    solver.add_repair_operator(make_repair_cluster(3));
    solver.add_repair_operator(make_repair_cluster(4));
    solver.add_repair_operator(make_repair_cluster(5));
    solver.add_repair_operator(make_repair_cluster(6));

    AlphaUCBConfig cfg;
    cfg.num_destroy = 6;  // 6 destroy операторов
    cfg.num_repair = 7;   // 7 repair операторов
    // Имена не указываем - будут использоваться автоматически D0, D1, ..., R0, R1, ...
    cfg.alpha = 0.1;
    AlphaUCB<MPState> selector(cfg);
    HillClimbing<MPState> accept;
    // SimulatedAnnealing<MPState> accept(1000, 0.99, 1e-9);

    // Функция для запуска ALNS с заданным seed
    auto run_alns = [&](int seed, bool verbose = false) -> ALNS<MPState>::Result {
        if (verbose) std::cout << "Starting ALNS with seed " << seed << std::endl;
        
        // Создаем новый генератор с заданным seed
        std::mt19937 local_rng(seed);
        
        // Создаем новый селектор
        AlphaUCB<MPState> local_selector(cfg);
        
        // Создаем новый ALNS solver
        ALNS<MPState> local_solver(seed);
        local_solver.add_destroy_operator(destroy_remove_random_mp);
        local_solver.add_destroy_operator(destroy_clear_courier);
        local_solver.add_destroy_operator(destroy_remove_worst_mp);
        local_solver.add_destroy_operator(remove_random_related(1, 2));
        local_solver.add_destroy_operator(remove_random_related(1, 3));
        local_solver.add_destroy_operator(remove_random_related(1, 4));
        local_solver.add_repair_operator(repair_owner_greedy);
        local_solver.add_repair_operator(repair_regret);
        local_solver.add_repair_operator(make_repair_cluster(2));
        local_solver.add_repair_operator(make_repair_cluster(3));
        local_solver.add_repair_operator(make_repair_cluster(4));
        local_solver.add_repair_operator(make_repair_cluster(5));
        local_solver.add_repair_operator(make_repair_cluster(6));
        
        // Запускаем ALNS
        return local_solver.iterate(init, local_selector, accept, 20000, verbose ? 1000 : 0);
    };
    
    std::cout << "Initial obj: " << init.objective() << "\n";
    
    // Запускаем 4 ALNS параллельно с разными seeds
    std::vector<std::future<ALNS<MPState>::Result>> futures;
    std::vector<int> seeds = {123, 456, 789, 101112};
    
    for (int seed : seeds) {
        futures.push_back(std::async(std::launch::async, run_alns, seed, false));
    }
    
    // Собираем результаты
    std::vector<ALNS<MPState>::Result> results;
    for (auto& future : futures) {
        results.push_back(future.get());
    }
    
    // Находим лучшее решение
    auto best_result = *std::min_element(results.begin(), results.end(), 
        [](const ALNS<MPState>::Result& a, const ALNS<MPState>::Result& b) {
            return a.best.objective() < b.best.objective();
        });
    
    std::cout << "Best obj from 4 parallel runs: " << best_result.best.objective() << "\n";
    
    auto res = best_result;
    // res.best.print_load_balance_stats();
    // Save final best routes to text for post-processing
    save_routes_txt(out_routes_path.c_str(), res.best.routes);

    return 0;
}
