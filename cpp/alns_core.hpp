#pragma once

#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <functional>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>
#include <iostream>

namespace alns_min {

enum class Outcome : int {
    Best = 0,
    Better = 1,
    Accept = 2,
    Reject = 3
};

// State concept: must provide double objective() const
struct StateConcept {
    double objective() const { return 0.0; }
};

using DestroyOperator = std::function<void(void* rng, void* state_in_out)>; // not used in this minimal core
using RepairOperator = std::function<void(void* rng, void* state_in_out)>;  // not used in this minimal core

// We keep generic function wrappers to allow user-provided operators on their own State type.
template <typename State>
using OperatorFn = std::function<State(const State& current, std::mt19937& rng)>;

// Acceptance criterion interface
template <typename State>
struct AcceptanceCriterion {
    virtual ~AcceptanceCriterion() = default;
    virtual bool operator()(std::mt19937& rng, const State& best, const State& current, const State& candidate) = 0;
};

// Hill Climbing: accept if candidate <= current
template <typename State>
struct HillClimbing : AcceptanceCriterion<State> {
    bool operator()(std::mt19937& /*rng*/, const State& /*best*/, const State& current, const State& candidate) override {
        return candidate.objective() <= current.objective();
    }
};

// Simulated Annealing: accept worse moves with probability exp(-delta / T) and cool temperature each call
template <typename State>
struct SimulatedAnnealing : AcceptanceCriterion<State> {
    double temperature;
    double coolingRate;
    double minTemperature;

    SimulatedAnnealing(double initialTemperature,
                       double coolingRate,
                       double minTemperature = 1e-9)
        : temperature(initialTemperature),
          coolingRate(coolingRate),
          minTemperature(minTemperature) {
        if (!(coolingRate > 0.0 && coolingRate < 1.0)) {
            throw std::invalid_argument("Cooling rate must be in (0,1)");
        }
        if (initialTemperature <= 0.0) {
            throw std::invalid_argument("Initial temperature must be > 0");
        }
        if (minTemperature <= 0.0) {
            throw std::invalid_argument("Minimum temperature must be > 0");
        }
    }

    bool operator()(std::mt19937& rng, const State& /*best*/, const State& current, const State& candidate) override {
        const auto curr_obj = current.objective();
        const auto cand_obj = candidate.objective();
        long long delta = static_cast<long long>(cand_obj - curr_obj);

        bool accept = false;
        if (delta <= 0) {
            accept = true;
        } else {
            const double T = std::max(temperature, minTemperature);
            const double prob = std::exp(-static_cast<double>(delta) / T);
            std::uniform_real_distribution<double> dist(0.0, 1.0);
            accept = dist(rng) < prob;
        }
        // geometric cooling per evaluation
        temperature = std::max(minTemperature, temperature * coolingRate);
        return accept;
    }
};

// Operator selection base (AlphaUCB will implement)
template <typename State>
struct OperatorSelectionScheme {
    virtual ~OperatorSelectionScheme() = default;
    virtual std::pair<int,int> select(std::mt19937& rng, const State& best, const State& current) = 0;
    virtual void update(const State& candidate, int d_idx, int r_idx, Outcome outcome) = 0;
};

// AlphaUCB selector for a num_destroy x num_repair action matrix
struct AlphaUCBConfig {
    std::array<double,4> scores{1.0, 0.5, 0.1, 0.0};
    double alpha{0.1};
    int num_destroy{0};
    int num_repair{0};
    std::vector<uint8_t> op_coupling; // size = D*R, 1=allowed, 0=disallowed
    std::vector<std::string> destroy_names; // optional, size D
    std::vector<std::string> repair_names;  // optional, size R
};

template <typename State>
class AlphaUCB : public OperatorSelectionScheme<State> {
public:
    explicit AlphaUCB(const AlphaUCBConfig& cfg)
        : scores_(cfg.scores), alpha_(cfg.alpha), D_(cfg.num_destroy), R_(cfg.num_repair) {
        if (D_ <= 0 || R_ <= 0) throw std::invalid_argument("Missing operators");
        if (alpha_ < 0.0 || alpha_ > 1.0) throw std::invalid_argument("alpha outside [0,1]");
        coupling_.assign(D_*R_, 1);
        if (!cfg.op_coupling.empty()) {
            if ((int)cfg.op_coupling.size() != D_*R_) throw std::invalid_argument("Invalid coupling size");
            coupling_ = cfg.op_coupling;
        }
        avg_rewards_.assign(D_*R_, 1.0);
        times_.assign(D_*R_, 0);

        // Names
        if (!cfg.destroy_names.empty() && (int)cfg.destroy_names.size() == D_) {
            destroy_names_ = cfg.destroy_names;
        } else {
            destroy_names_.resize(D_);
            for (int i = 0; i < D_; ++i) destroy_names_[i] = std::string("D") + std::to_string(i);
        }
        if (!cfg.repair_names.empty() && (int)cfg.repair_names.size() == R_) {
            repair_names_ = cfg.repair_names;
        } else {
            repair_names_.resize(R_);
            for (int i = 0; i < R_; ++i) repair_names_[i] = std::string("R") + std::to_string(i);
        }
    }

    std::pair<int,int> select(std::mt19937& /*rng*/, const State& /*best*/, const State& /*current*/) override {
        const int A = D_*R_;
        int best_idx = -1;
        double best_val = -std::numeric_limits<double>::infinity();
        for (int a = 0; a < A; ++a) {
            if (!coupling_[a]) continue;
            const double value = avg_rewards_[a] + std::sqrt((alpha_ * std::log(1.0 + static_cast<double>(iter_))) / (static_cast<double>(times_[a] + 1)));
            if (value > best_val) { best_val = value; best_idx = a; }
        }
        if (best_idx < 0) throw std::runtime_error("No allowed operator pairs");
        return { best_idx / R_, best_idx % R_ };
    }

    void update(const State& /*candidate*/, int d_idx, int r_idx, Outcome outcome) override {
        const int a = d_idx * R_ + r_idx;
        int t_a = times_[a];
        double r = avg_rewards_[a];
        double reward = scores_[static_cast<int>(outcome)];
        double avg = (t_a * r + reward) / static_cast<double>(t_a + 1);
        avg_rewards_[a] = avg;
        times_[a] = t_a + 1;
        ++iter_;
    }

    int num_destroy() const { return D_; }
    int num_repair() const { return R_; }

    // Debug accessors for logging
    const std::vector<double>& avg_rewards() const { return avg_rewards_; }
    const std::vector<int>& counts() const { return times_; }
    int iter() const { return iter_; }
    std::vector<double> ucb_values() const {
        std::vector<double> vals(D_*R_, 0.0);
        for (int a = 0; a < D_*R_; ++a) {
            if (!coupling_[a]) { vals[a] = -std::numeric_limits<double>::infinity(); continue; }
            vals[a] = avg_rewards_[a] + std::sqrt((alpha_ * std::log(1.0 + static_cast<double>(iter_))) / (static_cast<double>(times_[a] + 1)));
        }
        return vals;
    }
    const std::vector<std::string>& destroy_names() const { return destroy_names_; }
    const std::vector<std::string>& repair_names() const { return repair_names_; }
    std::string pair_name(int di, int ri) const {
        std::string dn = (di >= 0 && di < (int)destroy_names_.size()) ? destroy_names_[di] : (std::string("D") + std::to_string(di));
        std::string rn = (ri >= 0 && ri < (int)repair_names_.size()) ? repair_names_[ri] : (std::string("R") + std::to_string(ri));
        return dn + " + " + rn;
    }

private:
    std::array<double,4> scores_;
    double alpha_;
    int D_;
    int R_;
    std::vector<uint8_t> coupling_;
    std::vector<double> avg_rewards_;
    std::vector<int> times_;
    int iter_{0};
    std::vector<std::string> destroy_names_;
    std::vector<std::string> repair_names_;
};

// Minimal ALNS core
template <typename State>
class ALNS {
public:
    using Operator = OperatorFn<State>;
    using IterationLogger = std::function<void(int /*it*/, const State& /*best*/, const State& /*curr*/)>;

    explicit ALNS(std::mt19937::result_type seed = 123)  // Фиксированный seed для воспроизводимости
        : rng_(seed) {}

    void add_destroy_operator(const Operator& op) { destroy_ops_.push_back(op); }
    void add_repair_operator(const Operator& op) { repair_ops_.push_back(op); }

    void set_iteration_logger(IterationLogger logger) { iteration_logger_ = std::move(logger); }

    struct Result { State best; int iterations{0}; };

    template <typename Selector>
    Result iterate(const State& initial,
                   Selector& selector,
                   AcceptanceCriterion<State>& accept,
                   int max_iterations,
                   int log_every = 0) {
        if (destroy_ops_.empty() || repair_ops_.empty())
            throw std::invalid_argument("Missing destroy or repair operators");

        State best = initial;
        State curr = initial;

        for (int it = 0; it < max_iterations; ++it) {
            auto [d_idx, r_idx] = selector.select(rng_, best, curr);
            const auto& d_op = destroy_ops_.at(d_idx);
            const auto& r_op = repair_ops_.at(r_idx);
            State destroyed = d_op(curr, rng_);
            State cand = r_op(destroyed, rng_);

            Outcome outcome = determine_outcome(accept, best, curr, cand);
            selector.update(cand, d_idx, r_idx, outcome);

            if (outcome == Outcome::Best) {
                best = cand; curr = cand;
            } else if (outcome == Outcome::Reject) {
                // keep as is
            } else {
                curr = cand;
            }

            if (log_every > 0 && (it % log_every == 0)) {
                auto best_obj = best.objective();
                auto curr_obj = curr.objective();
                std::cout << "it=" << it << " curr=" << curr_obj << " best=" << best_obj;
                std::string op_name;
                if (auto* ucb = dynamic_cast<AlphaUCB<State>*>(&selector)) {
                    op_name = ucb->pair_name(d_idx, r_idx);
                } else {
                    op_name = std::string("(") + std::to_string(d_idx) + "," + std::to_string(r_idx) + ")";
                }
                std::cout << " op=" << op_name;
                if (iteration_logger_) iteration_logger_(it, best, curr);
                std::cout << "\n";
                // Periodically dump UCB scores
                if (it % 1000 == 0) {
                    if (auto* ucb = dynamic_cast<AlphaUCB<State>*>(&selector)) {
                        auto vals = ucb->ucb_values();
                        const auto& avgs = ucb->avg_rewards();
                        const auto& cnts = ucb->counts();
                        std::cout << "ucb:";
                        for (int di = 0; di < ucb->num_destroy(); ++di) {
                            for (int ri = 0; ri < ucb->num_repair(); ++ri) {
                                int a = di * ucb->num_repair() + ri;
                                std::cout << " [" << ucb->pair_name(di, ri) << ":" << vals[a] << "]";
                            }
                        }
                        std::cout << "\n";
                        std::cout << "avg:";
                        for (int di = 0; di < ucb->num_destroy(); ++di) {
                            for (int ri = 0; ri < ucb->num_repair(); ++ri) {
                                int a = di * ucb->num_repair() + ri;
                                std::cout << " [" << ucb->pair_name(di, ri) << ":" << avgs[a] << " n=" << cnts[a] << "]";
                            }
                        }
                        std::cout << "\n";
                    }
                }
            }
        }

        return Result{best, max_iterations};
    }

private:
    Outcome determine_outcome(AcceptanceCriterion<State>& accept,
                              const State& best,
                              const State& curr,
                              const State& cand) {
        Outcome outcome = Outcome::Reject;
        if (accept(rng_, best, curr, cand)) {
            outcome = Outcome::Accept;
            if (cand.objective() < curr.objective()) outcome = Outcome::Better;
        }
        if (cand.objective() < best.objective()) outcome = Outcome::Best;
        return outcome;
    }

    std::mt19937 rng_;
    std::vector<Operator> destroy_ops_;
    std::vector<Operator> repair_ops_;
    IterationLogger iteration_logger_{};
};

} // namespace alns_min


