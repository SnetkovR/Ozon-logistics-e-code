#pragma once

#include <random>
#include <algorithm>
#include <vector>
#include <limits>
#include <cstdlib>

#include "alns_core.hpp"
#include "vrp_core.hpp"
#include "mp_state.hpp"

namespace alns_min {

// All operators share the same signature: OperatorFn<MPState>

inline std::pair<bool,long long> plan_insert_orders_into_courier(const MPState& s,
                                                                int courier_idx,
                                                                const std::vector<int>& orders,
                                                                const std::vector<int>& orders_mps,
                                                                std::vector<int>& positions_out) {
    positions_out.clear();
    if (orders.empty()) return {false, 0};
    if (orders.size() != orders_mps.size()) return {false, 0};
    std::vector<int> temp_r = s.routes[courier_idx];
    long long current_cost = compute_route_cost(*s.dist, *s.service, courier_idx, temp_r, s.order_to_mp);
    long long total_delta = 0;
    for (size_t idx = 0; idx < orders.size(); ++idx) {
        int ord = orders[idx];
        int mp = orders_mps[idx];
        long long best_delta = std::numeric_limits<long long>::max();
        int best_pos = -1;
        for (int pos = 0; pos <= (int)temp_r.size(); ++pos) {
            long long delta_travel = insert_delta_order(*s.dist, temp_r, pos, ord);
            long long delta = delta_travel + s.service->get(courier_idx, mp);
            long long new_cost = current_cost + delta;
            if (new_cost <= s.travel_time_limit && delta < best_delta) { best_delta = delta; best_pos = pos; }
        }
        if (best_pos < 0) return {false, 0};
        total_delta += best_delta;
        current_cost += best_delta;
        temp_r.insert(temp_r.begin() + best_pos, ord);
        positions_out.push_back(best_pos);
    }
    return {true, total_delta};
}

inline OperatorFn<MPState> destroy_remove_random_mp(int num_micropolygons) {
    return [=](const MPState& s, std::mt19937& rng) {
        MPState out = s;
        if (num_micropolygons <= 0) return out;
        std::uniform_int_distribution<int> mpd(0, num_micropolygons - 1);
        int mp = mpd(rng);
        for (int k = 0; k < (int)out.routes.size(); ++k) {
            auto& r = out.routes[k];
            if (r.empty()) continue;
            bool removed_any = false;
            for (int i = (int)r.size() - 1; i >= 0; --i) {
                if (out.order_to_mp[r[i]] == mp) { r.erase(r.begin() + i); removed_any = true; }
            }
            if (removed_any) {
                if (std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp) == out.unassigned_mps.end())
                    out.unassigned_mps.push_back(mp);
                break;
            }
        }
        return out;
    };
}

// Factory: remove K random micropolygons currently present across any routes
inline OperatorFn<MPState> destroy_remove_random_mps(int num_to_remove) {
    return [=](const MPState& s, std::mt19937& rng) {
        MPState out = s;
        int M = (int)out.mp_owner.size();
        if (M <= 0 || num_to_remove <= 0) return out;

        // Build list of micropolygons currently present in any route
        std::vector<char> mp_present(M, 0);
        for (const auto& r : out.routes) {
            for (int ord : r) {
                int mp = out.order_to_mp[ord];
                if (mp >= 0 && mp < M) mp_present[mp] = 1;
            }
        }
        std::vector<int> present_list;
        present_list.reserve(M);
        for (int mp = 0; mp < M; ++mp) if (mp_present[mp]) present_list.push_back(mp);
        if (present_list.empty()) return out;

        std::shuffle(present_list.begin(), present_list.end(), rng);
        int take = std::min((int)present_list.size(), num_to_remove);
        for (int i = 0; i < take; ++i) {
            int mp = present_list[i];
            bool already_unassigned = std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp) != out.unassigned_mps.end();
            for (int k = 0; k < (int)out.routes.size(); ++k) {
                auto& r = out.routes[k];
                if (r.empty()) continue;
                for (int j = (int)r.size() - 1; j >= 0; --j) {
                    if (out.order_to_mp[r[j]] == mp) r.erase(r.begin() + j);
                }
            }
            if (!already_unassigned) out.unassigned_mps.push_back(mp);
        }
        return out;
    };
}

inline OperatorFn<MPState> destroy_clear_courier() {
    return [](const MPState& s, std::mt19937& rng) {
        MPState out = s;
        std::vector<int> non_empty;
        for (int k = 0; k < (int)out.routes.size(); ++k) if (!out.routes[k].empty()) non_empty.push_back(k);
        if (non_empty.empty()) return out;
        std::uniform_int_distribution<size_t> kd(0, non_empty.size() - 1);
        int k = non_empty[kd(rng)];
        // collect unique micropolygons on this route
        int M = (int)out.mp_owner.size();
        std::vector<char> seen(M, 0);
        for (int ord : out.routes[k]) {
            int mp = out.order_to_mp[ord];
            if (mp >= 0 && mp < M) seen[mp] = 1;
        }
        for (int mp = 0; mp < M; ++mp) if (seen[mp]) {
            if (std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp) == out.unassigned_mps.end())
                out.unassigned_mps.push_back(mp);
        }
        out.routes[k].clear();
        return out;
    };
}

inline OperatorFn<MPState> destroy_remove_worst_mp() {
    return [](const MPState& s, std::mt19937& /*rng*/) {
        MPState out = s;
        long long best_gain = -1;
        int best_k = -1;
        int best_mp = -1;
        std::vector<int> best_new_route;
        const Int32Matrix& order_dist = *out.dist;
        const Int32Matrix& service_mp = *out.service;
        int M = (int)out.mp_owner.size();
        for (int k = 0; k < (int)out.routes.size(); ++k) {
            const auto& r = out.routes[k];
            if (r.empty()) continue;
            // collect MPs present in this route
            std::vector<char> seen(M, 0);
            for (int ord : r) { int mp = out.order_to_mp[ord]; if (mp >= 0 && mp < M) seen[mp] = 1; }
            long long route_cost = compute_route_cost(order_dist, service_mp, k, r, out.order_to_mp);
            for (int mp = 0; mp < M; ++mp) if (seen[mp]) {
                std::vector<int> r2;
                r2.reserve(r.size());
                for (int ord : r) if (out.order_to_mp[ord] != mp) r2.push_back(ord);
                long long route_cost2 = compute_route_cost(order_dist, service_mp, k, r2, out.order_to_mp);
                if (route_cost2 == (1LL<<62)) continue;
                long long gain = route_cost - route_cost2;
                if (gain > best_gain) { best_gain = gain; best_k = k; best_mp = mp; best_new_route = std::move(r2); }
            }
        }
        if (best_k >= 0 && best_mp >= 0) {
            out.routes[best_k] = std::move(best_new_route);
            if (std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), best_mp) == out.unassigned_mps.end())
                out.unassigned_mps.push_back(best_mp);
        }
        return out;
    };
}

inline OperatorFn<MPState> destroy_remove_random_related(int N_current, int M_other) {
    return [=](const MPState& s, std::mt19937& rng) {
        MPState out = s;
        int M = (int)out.mp_owner.size();
        if (M <= 0) return out;

        // Build list of micropolygons currently present in any route
        std::vector<char> mp_present(M, 0);
        for (const auto& r : out.routes) {
            for (int ord : r) {
                int mp = out.order_to_mp[ord];
                if (mp >= 0 && mp < M) mp_present[mp] = 1;
            }
        }
        std::vector<int> present_list;
        present_list.reserve(M);
        for (int mp = 0; mp < M; ++mp) if (mp_present[mp]) present_list.push_back(mp);
        if (present_list.empty()) return out;

        // Pick random seed micropolygon from those present
        std::uniform_int_distribution<size_t> ud(0, present_list.size() - 1);
        int seed_mp = present_list[ud(rng)];

        // Determine owner courier of seed
        int owner = -1;
        if (seed_mp >= 0 && seed_mp < (int)out.mp_owner.size()) owner = out.mp_owner[seed_mp];
        if (owner < 0 || owner >= (int)out.routes.size()) {
            for (int k = 0; k < (int)out.routes.size() && owner < 0; ++k) {
                for (int ord : out.routes[k]) {
                    if (out.order_to_mp[ord] == seed_mp) { owner = k; break; }
                }
            }
            if (owner < 0) return out;
        }

        auto mp_distance = [&](int a, int b) -> int32_t {
            if (out.mp_dist && out.mp_dist->rows == M && out.mp_dist->cols == M) return out.mp_dist->get(a, b);
            return std::abs(a - b);
        };

        // Collect unique mps on owner's route (excluding seed)
        std::vector<char> on_owner(M, 0);
        for (int ord : out.routes[owner]) {
            int mp = out.order_to_mp[ord];
            if (mp >= 0 && mp < M) on_owner[mp] = 1;
        }
        on_owner[seed_mp] = 0;
        std::vector<int> owner_mps;
        for (int mp = 0; mp < M; ++mp) if (on_owner[mp]) owner_mps.push_back(mp);
        std::sort(owner_mps.begin(), owner_mps.end(), [&](int a, int b){ return mp_distance(seed_mp, a) < mp_distance(seed_mp, b); });

        // Collect unique mps on other couriers (excluding seed and those already counted)
        std::vector<char> on_others(M, 0);
        for (int k = 0; k < (int)out.routes.size(); ++k) if (k != owner) {
            for (int ord : out.routes[k]) {
                int mp = out.order_to_mp[ord];
                if (mp >= 0 && mp < M) on_others[mp] = 1;
            }
        }
        on_others[seed_mp] = 0;
        for (int mp : owner_mps) on_others[mp] = on_others[mp] ? 1 : 0;
        std::vector<int> other_mps;
        for (int mp = 0; mp < M; ++mp) if (on_others[mp] && !on_owner[mp]) other_mps.push_back(mp);
        std::sort(other_mps.begin(), other_mps.end(), [&](int a, int b){ return mp_distance(seed_mp, a) < mp_distance(seed_mp, b); });

        // Choose targets: N from owner's route, M from others
        int take_curr = std::min(N_current, (int)owner_mps.size());
        int take_other = std::min(M_other, (int)other_mps.size());
        std::vector<int> to_remove;
        to_remove.push_back(seed_mp);
        for (int i = 0; i < take_curr; ++i) to_remove.push_back(owner_mps[i]);
        for (int i = 0; i < take_other; ++i) to_remove.push_back(other_mps[i]);

        for (int mp : to_remove) {
            bool already_unassigned = std::find(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp) != out.unassigned_mps.end();
            for (int k = 0; k < (int)out.routes.size(); ++k) {
                auto& r = out.routes[k];
                if (r.empty()) continue;
                for (int i = (int)r.size() - 1; i >= 0; --i) {
                    if (out.order_to_mp[r[i]] == mp) r.erase(r.begin() + i);
                }
            }
            if (!already_unassigned) out.unassigned_mps.push_back(mp);
        }

        return out;
    };
}

inline std::pair<bool,long long> plan_insert_mp_into_courier(const MPState& s,
                                                             int mp,
                                                             int courier_idx,
                                                             std::vector<int>& positions_out) {
    const auto& mp_orders = s.mp_orders ? *s.mp_orders : std::vector<std::vector<int>>{};
    const auto& orders = (mp >= 0 && mp < (int)mp_orders.size()) ? mp_orders[mp] : std::vector<int>{};
    if (orders.empty()) { positions_out.clear(); return {false, 0}; }
    std::vector<int> orders_mps(orders.size(), mp);
    return plan_insert_orders_into_courier(s, courier_idx, orders, orders_mps, positions_out);
}

inline OperatorFn<MPState> repair_owner_greedy() {
    return [](const MPState& s, std::mt19937& rng) {
        MPState out = s;
        std::shuffle(out.unassigned_mps.begin(), out.unassigned_mps.end(), rng);
        const auto& mp_orders = out.mp_orders ? *out.mp_orders : std::vector<std::vector<int>>{};
        for (int mp : out.unassigned_mps) {
            const auto& orders = (mp >= 0 && mp < (int)mp_orders.size()) ? mp_orders[mp] : std::vector<int>{};
            if (orders.empty()) continue;
            int owner = (mp >= 0 && mp < (int)out.mp_owner.size()) ? out.mp_owner[mp] : -1;
            if (owner < 0) {
                long long best_cost = std::numeric_limits<long long>::max();
                int chosen = 0;
                for (int k = 0; k < (int)out.routes.size(); ++k) {
                    long long sum = (long long)out.service->get(k, mp) * (long long)orders.size();
                    if (sum < best_cost) { best_cost = sum; chosen = k; }
                }
                owner = chosen;
                out.mp_owner[mp] = owner;
            }
            std::vector<int> positions;
            std::vector<int> orders_mps(orders.size(), mp);
            auto res = plan_insert_orders_into_courier(out, owner, orders, orders_mps, positions);
            if (res.first) {
                auto& r = out.routes[owner];
                for (size_t idx = 0; idx < orders.size(); ++idx) {
                    r.insert(r.begin() + positions[idx], orders[idx]);
                }
            }
        }
        out.unassigned_mps.clear();
        return out;
    };
}

inline OperatorFn<MPState> repair_regret() {
    return [](const MPState& s, std::mt19937& /*rng*/) {
        MPState out = s;
        if (out.unassigned_mps.empty()) return out;
        const auto& mp_orders = out.mp_orders ? *out.mp_orders : std::vector<std::vector<int>>{};
        int best_mp = -1;
        int best_k = -1;
        long long best_regret = -1;
        std::vector<int> best_positions;
        for (int mp : out.unassigned_mps) {
            long long first = std::numeric_limits<long long>::max();
            long long second = std::numeric_limits<long long>::max();
            int first_k = -1;
            std::vector<int> first_positions;
            for (int k = 0; k < (int)out.routes.size(); ++k) {
                std::vector<int> positions;
                auto res = plan_insert_mp_into_courier(out, mp, k, positions);
                bool feas = res.first; long long delta = res.second;
                if (!feas) continue;
                if (delta < first) {
                    second = first;
                    first = delta;
                    first_k = k;
                    first_positions = positions;
                } else if (delta < second) {
                    second = delta;
                }
            }
            if (first_k >= 0) {
                long long regret = (second == std::numeric_limits<long long>::max()) ? 0 : (second - first);
                if (regret > best_regret) {
                    best_regret = regret;
                    best_mp = mp;
                    best_k = first_k;
                    best_positions = first_positions;
                }
            }
        }
        if (best_mp >= 0 && best_k >= 0) {
            auto& r = out.routes[best_k];
            const auto& orders = (best_mp >= 0 && best_mp < (int)mp_orders.size()) ? mp_orders[best_mp] : std::vector<int>{};
            for (size_t i = 0; i < orders.size(); ++i) {
                int pos = best_positions[i];
                r.insert(r.begin() + pos, orders[i]);
            }
            out.mp_owner[best_mp] = best_k;
            out.unassigned_mps.erase(std::remove(out.unassigned_mps.begin(), out.unassigned_mps.end(), best_mp), out.unassigned_mps.end());
        }
        return out;
    };
}

inline OperatorFn<MPState> repair_regret_group(int group_size) {
    return [=](const MPState& s, std::mt19937& /*rng*/) {
        MPState out = s;
        if (out.unassigned_mps.empty() || group_size <= 0) return out;
        const auto& mp_orders = out.mp_orders ? *out.mp_orders : std::vector<std::vector<int>>{};
        int M = (int)out.mp_owner.size();

        auto build_group_from_seed = [&](int seed) {
            std::vector<int> group;
            group.push_back(seed);
            if (group_size > 1) {
                std::vector<int> candidates;
                candidates.reserve(out.unassigned_mps.size());
                for (int mp : out.unassigned_mps) if (mp != seed) candidates.push_back(mp);
                if (out.mp_dist && out.mp_dist->rows == M && out.mp_dist->cols == M) {
                    std::sort(candidates.begin(), candidates.end(), [&](int a, int b) {
                        return out.mp_dist->get(seed, a) < out.mp_dist->get(seed, b);
                    });
                }
                for (int i = 0; i < group_size - 1 && i < (int)candidates.size(); ++i) group.push_back(candidates[i]);
            }
            return group;
        };

        long long best_regret = -1;
        int best_k = -1;
        std::vector<int> best_group;
        std::vector<int> best_positions;
        std::vector<int> best_orders;
        std::vector<int> best_orders_mps;

        // Try each seed as the start of a group
        for (int seed : out.unassigned_mps) {
            auto group = build_group_from_seed(seed);
            // Build combined orders for this group
            std::vector<int> group_orders;
            std::vector<int> group_orders_mps;
            for (int mp : group) {
                if (mp < 0 || mp >= (int)mp_orders.size()) continue;
                const auto& ords = mp_orders[mp];
                if (ords.empty()) continue;
                group_orders.insert(group_orders.end(), ords.begin(), ords.end());
                group_orders_mps.insert(group_orders_mps.end(), ords.size(), mp);
            }
            if (group_orders.empty()) continue;

            long long first = std::numeric_limits<long long>::max();
            long long second = std::numeric_limits<long long>::max();
            int first_k = -1;
            std::vector<int> first_positions;
            for (int k = 0; k < (int)out.routes.size(); ++k) {
                std::vector<int> positions;
                auto res = plan_insert_orders_into_courier(out, k, group_orders, group_orders_mps, positions);
                bool feas = res.first; long long delta = res.second;
                if (!feas) continue;
                if (delta < first) {
                    second = first;
                    first = delta;
                    first_k = k;
                    first_positions = positions;
                } else if (delta < second) {
                    second = delta;
                }
            }
            if (first_k >= 0) {
                long long regret = (second == std::numeric_limits<long long>::max()) ? 0 : (second - first);
                if (regret > best_regret) {
                    best_regret = regret;
                    best_k = first_k;
                    best_group = std::move(group);
                    best_positions = std::move(first_positions);
                    best_orders = std::move(group_orders);
                    best_orders_mps = std::move(group_orders_mps);
                }
            }
        }

        if (best_k >= 0 && !best_orders.empty()) {
            auto& r = out.routes[best_k];
            for (size_t i = 0; i < best_orders.size(); ++i) {
                r.insert(r.begin() + best_positions[i], best_orders[i]);
            }
            for (int mp : best_group) {
                out.mp_owner[mp] = best_k;
                out.unassigned_mps.erase(std::remove(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp), out.unassigned_mps.end());
            }
        }
        return out;
    };
}

inline OperatorFn<MPState> repair_cluster_k(int cluster_size) {
    return [=](const MPState& s, std::mt19937& rng) {
        MPState out = s;
        if (out.unassigned_mps.empty() || cluster_size <= 0) return out;
        const auto& mp_orders = out.mp_orders ? *out.mp_orders : std::vector<std::vector<int>>{};
        int M = (int)out.mp_owner.size();
        std::uniform_int_distribution<size_t> ud(0, out.unassigned_mps.size() - 1);
        int seed = out.unassigned_mps[ud(rng)];
        std::vector<int> cluster;
        cluster.push_back(seed);
        if (cluster_size > 1) {
            std::vector<int> candidates;
            candidates.reserve(out.unassigned_mps.size());
            for (int mp : out.unassigned_mps) if (mp != seed) candidates.push_back(mp);
            if (out.mp_dist && out.mp_dist->rows == M && out.mp_dist->cols == M) {
                std::sort(candidates.begin(), candidates.end(), [&](int a, int b) {
                    return out.mp_dist->get(seed, a) < out.mp_dist->get(seed, b);
                });
            }
            for (int i = 0; i < cluster_size - 1 && i < (int)candidates.size(); ++i) cluster.push_back(candidates[i]);
        }

        // Insert each micropolygon independently into its best courier
        for (int mp : cluster) {
            int best_k = -1; long long best_delta = std::numeric_limits<long long>::max(); std::vector<int> best_pos;
            for (int k = 0; k < (int)out.routes.size(); ++k) {
                std::vector<int> positions;
                auto res = plan_insert_mp_into_courier(out, mp, k, positions);
                bool feas = res.first; long long delta = res.second;
                if (feas && delta < best_delta) { best_delta = delta; best_k = k; best_pos = positions; }
            }
            if (best_k >= 0) {
                auto& r = out.routes[best_k];
                const auto& orders = (mp >= 0 && mp < (int)mp_orders.size()) ? mp_orders[mp] : std::vector<int>{};
                for (size_t i = 0; i < orders.size(); ++i) {
                    r.insert(r.begin() + best_pos[i], orders[i]);
                }
                out.mp_owner[mp] = best_k;
                out.unassigned_mps.erase(std::remove(out.unassigned_mps.begin(), out.unassigned_mps.end(), mp), out.unassigned_mps.end());
            }
        }
        return out;
    };
}

} // namespace alns_min


