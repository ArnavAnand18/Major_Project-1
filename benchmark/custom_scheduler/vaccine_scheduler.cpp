// Offline planner for the vaccine benchmark's conflict-free submission waves.
#include <algorithm>
#include <charconv>
#include <chrono>
#include <fstream>
#include <iostream>
#include <numeric>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace {

using Index = std::size_t;
using Waves = std::vector<std::vector<Index>>;
using Graph = std::vector<std::vector<Index>>;
constexpr Index graph_search_limit = 800;

struct Job {
  std::string id;
  std::vector<Index> writes;
  std::vector<Index> reads;
};

struct AccountAccess {
  std::vector<Index> writers;
  std::vector<Index> readers;
};

struct Workload {
  std::vector<Job> jobs;
  std::vector<AccountAccess> accounts;
};

struct Plan {
  Waves waves;
  std::string_view strategy;
};

std::vector<std::string> split(const std::string& value, char delimiter) {
  std::vector<std::string> values;
  std::stringstream stream(value);
  std::string field;
  while (std::getline(stream, field, delimiter)) values.push_back(field);
  if (!value.empty() && value.back() == delimiter) values.emplace_back();
  return values;
}

std::optional<Index> find_column(const std::vector<std::string>& header,
                                 const std::string& name) {
  const auto found = std::find(header.begin(), header.end(), name);
  if (found == header.end()) return std::nullopt;
  return static_cast<Index>(found - header.begin());
}

Workload read_workload(const std::string& path) {
  std::ifstream input(path);
  if (!input) throw std::runtime_error("Cannot open input manifest: " + path);

  std::string line;
  if (!std::getline(input, line)) throw std::runtime_error("Manifest is empty");
  if (!line.empty() && line.back() == '\r') line.pop_back();
  const auto header = split(line, '\t');
  const auto id_column = find_column(header, "transaction_id");
  const auto writes_column = find_column(header, "writable_accounts");
  const auto reads_column = find_column(header, "readonly_accounts");
  if (!id_column || !writes_column) {
    throw std::runtime_error("Manifest must declare transaction_id and writable_accounts");
  }

  Workload workload;
  std::unordered_map<std::string, Index> account_ids;
  std::unordered_set<std::string> job_ids;
  while (std::getline(input, line)) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    if (line.empty()) continue;
    const auto fields = split(line, '\t');
    if (fields.size() <= std::max(*id_column, *writes_column) ||
        fields[*id_column].empty() || fields[*writes_column].empty()) {
      throw std::runtime_error("Manifest row is missing its ID or writable accounts");
    }

    Job job{fields[*id_column], {}, {}};
    if (!job_ids.insert(job.id).second) {
      throw std::runtime_error("Duplicate transaction ID: " + job.id);
    }
    // A write takes precedence when an account is declared in both lists.
    std::unordered_set<Index> seen_accounts;
    auto record = [&](const std::string& field, std::vector<Index>& destination,
                      std::vector<Index> AccountAccess::*access) {
      for (const auto& name : split(field, '|')) {
        if (name.empty()) throw std::runtime_error("Empty account name in " + job.id);
        const auto [entry, inserted] = account_ids.try_emplace(name, workload.accounts.size());
        if (inserted) workload.accounts.emplace_back();
        const Index account = entry->second;
        if (seen_accounts.insert(account).second) {
          destination.push_back(account);
          (workload.accounts[account].*access).push_back(workload.jobs.size());
        }
      }
    };
    record(fields[*writes_column], job.writes, &AccountAccess::writers);
    if (reads_column && *reads_column < fields.size()) {
      record(fields[*reads_column], job.reads, &AccountAccess::readers);
    }
    workload.jobs.push_back(std::move(job));
  }
  if (!input.eof()) throw std::runtime_error("Could not read the entire manifest");
  if (workload.jobs.empty()) throw std::runtime_error("Manifest contains no transactions");
  return workload;
}

std::vector<Index> legacy_scores(const Workload& workload) {
  std::vector<Index> scores(workload.jobs.size(), 0);
  for (const auto& account : workload.accounts) {
    for (const Index job : account.writers) scores[job] += account.writers.size() - 1;
  }
  return scores;
}

Index wave_lower_bound(const Workload& workload, Index workers) {
  auto divide_up = [workers](Index jobs) { return jobs / workers + (jobs % workers != 0); };
  Index bound = divide_up(workload.jobs.size());
  for (const auto& account : workload.accounts) {
    // Each writer occupies a separate wave, and readers of this account
    // must fit into additional, writer-free waves.
    bound = std::max(bound, account.writers.size() + divide_up(account.readers.size()));
  }
  return bound;
}

struct WaveLocks {
  std::unordered_set<Index> writes;
  std::unordered_set<Index> reads;

  bool allows(const Job& job) const {
    return std::none_of(job.writes.begin(), job.writes.end(), [&](Index key) {
      return writes.contains(key) || reads.contains(key);
    }) && std::none_of(job.reads.begin(), job.reads.end(), [&](Index key) {
      return writes.contains(key);
    });
  }

  void add(const Job& job) {
    writes.insert(job.writes.begin(), job.writes.end());
    reads.insert(job.reads.begin(), job.reads.end());
  }
};

Waves first_fit(const Workload& workload, const std::vector<Index>& order, Index workers) {
  Waves waves;
  std::vector<WaveLocks> locks;
  for (const Index index : order) {
    const auto& job = workload.jobs[index];
    Index wave = 0;
    while (wave < waves.size() &&
           (waves[wave].size() == workers || !locks[wave].allows(job))) {
      ++wave;
    }
    if (wave == waves.size()) {
      waves.emplace_back();
      locks.emplace_back();
    }
    waves[wave].push_back(index);
    locks[wave].add(job);
  }
  return waves;
}

Graph build_conflict_graph(const Workload& workload) {
  Graph graph(workload.jobs.size());
  auto connect = [&](Index first, Index second) {
    graph[first].push_back(second);
    graph[second].push_back(first);
  };
  for (const auto& access : workload.accounts) {
    for (Index i = 0; i < access.writers.size(); ++i) {
      const Index writer = access.writers[i];
      for (Index j = i + 1; j < access.writers.size(); ++j) {
        connect(writer, access.writers[j]);
      }
      for (const Index reader : access.readers) connect(writer, reader);
    }
  }
  for (auto& neighbors : graph) {
    std::sort(neighbors.begin(), neighbors.end());
    neighbors.erase(std::unique(neighbors.begin(), neighbors.end()), neighbors.end());
  }
  return graph;
}

// Capacitated DSATUR. A transaction seeing more different conflicting waves
// has fewer available choices. Prefer it, then favor remaining degree and
// manifest order. Full waves obey the identical worker limit as first fit.
Waves pack_by_saturation(const Graph& graph, Index workers, Index incumbent) {
  const Index size = graph.size();
  Waves waves;
  std::vector<bool> placed(size, false);
  std::vector<Index> saturation(size, 0);
  std::vector<Index> remaining_degree;
  remaining_degree.reserve(size);
  for (const auto& neighbors : graph) remaining_degree.push_back(neighbors.size());
  std::vector<std::vector<bool>> blocked(size, std::vector<bool>(incumbent, false));

  for (Index step = 0; step < size; ++step) {
    Index chosen = size;
    for (Index job = 0; job < size; ++job) {
      if (!placed[job] && (chosen == size ||
          std::pair(saturation[job], remaining_degree[job]) >
          std::pair(saturation[chosen], remaining_degree[chosen]))) {
        chosen = job;
      }
    }
    Index wave = 0;
    while (wave < waves.size() &&
           (waves[wave].size() == workers || blocked[chosen][wave])) {
      ++wave;
    }
    if (wave == waves.size()) {
      // The caller already has a feasible plan at the incumbent wave count.
      if (wave + 1 == incumbent) return {};
      waves.emplace_back();
    }
    waves[wave].push_back(chosen);
    placed[chosen] = true;
    if (waves[wave].size() == workers) {
      // A full wave is unavailable to all remaining jobs, so it should
      // contribute zero to their relative saturation.
      for (Index job = 0; job < size; ++job) {
        if (!placed[job] && blocked[job][wave]) --saturation[job];
      }
    }
    for (const Index neighbor : graph[chosen]) {
      if (placed[neighbor]) continue;
      --remaining_degree[neighbor];
      if (!blocked[neighbor][wave]) {
        blocked[neighbor][wave] = true;
        if (waves[wave].size() < workers) ++saturation[neighbor];
      }
    }
  }
  return waves;
}

Plan plan_workload(const Workload& workload, const std::vector<Index>& scores,
                   Index workers, Index lower_bound, std::string_view policy) {
  std::vector<Index> order(workload.jobs.size());
  std::iota(order.begin(), order.end(), Index{0});

  Plan best;
  if (policy != "legacy") {
    best = {first_fit(workload, order, workers), "fifo"};
    if (policy == "fifo" || best.waves.size() == lower_bound) return best;
  }
  std::sort(order.begin(), order.end(), [&](Index first, Index second) {
    if (scores[first] != scores[second]) return scores[first] > scores[second];
    return workload.jobs[first].id < workload.jobs[second].id;
  });
  auto legacy = first_fit(workload, order, workers);
  if (policy == "legacy") return {std::move(legacy), "most-conflicting-first"};
  if (legacy.size() < best.waves.size()) {
    best = {std::move(legacy), "most-conflicting-first"};
  }
  if (best.waves.size() > lower_bound && workload.jobs.size() <= graph_search_limit) {
    auto packed = pack_by_saturation(build_conflict_graph(workload), workers, best.waves.size());
    if (!packed.empty()) return {std::move(packed), "dsatur"};
  }
  return best;
}

void write_schedule(const std::string& path, const Workload& workload,
                    const std::vector<Index>& scores, const Plan& plan,
                    std::string_view policy) {
  std::ofstream output(path);
  if (!output) throw std::runtime_error("Cannot write output schedule: " + path);
  output << "transaction_id\twave\tposition\tconflict_score\tscheduler\n";
  for (Index wave = 0; wave < plan.waves.size(); ++wave) {
    for (Index position = 0; position < plan.waves[wave].size(); ++position) {
      const Index job = plan.waves[wave][position];
      output << workload.jobs[job].id << '\t' << wave + 1 << '\t' << position + 1
             << '\t' << scores[job] << '\t';
      if (policy == "adaptive") output << "adaptive:";
      output << plan.strategy << '\n';
    }
  }
  output.close();
  if (!output) throw std::runtime_error("Could not finish writing " + path);
}

}  // namespace

int main(int argc, char** argv) {
  if ((argc != 5 && argc != 7) || std::string_view(argv[3]) != "--threads" ||
      (argc == 7 && std::string_view(argv[5]) != "--policy")) {
    std::cerr << "Usage: vaccine_scheduler <workload.tsv> <schedule.tsv> "
                 "--threads <2|4|8|16|32> [--policy <adaptive|fifo|legacy>]\n";
    return 2;
  }

  try {
    const std::string_view workers_arg(argv[4]);
    Index workers = 0;
    const auto [end, error] = std::from_chars(workers_arg.begin(), workers_arg.end(), workers);
    if (error != std::errc{} || end != workers_arg.end() ||
        (workers != 2 && workers != 4 && workers != 8 && workers != 16 && workers != 32)) {
      throw std::runtime_error("--threads must be one of 2, 4, 8, 16, or 32");
    }
    const std::string_view policy = argc == 7 ? argv[6] : "adaptive";
    if (policy != "adaptive" && policy != "legacy" && policy != "fifo") {
      throw std::runtime_error("--policy must be adaptive, legacy, or fifo");
    }

    const auto workload = read_workload(argv[1]);
    const auto started = std::chrono::steady_clock::now();
    const auto scores = legacy_scores(workload);
    const auto lower_bound = wave_lower_bound(workload, workers);
    const Plan plan = plan_workload(workload, scores, workers, lower_bound, policy);
    const auto elapsed = std::chrono::duration<double, std::micro>(
        std::chrono::steady_clock::now() - started).count();
    write_schedule(argv[2], workload, scores, plan, policy);
    std::cout << "Scheduled " << workload.jobs.size() << " transactions with "
              << workers << " worker slots.\n"
              << "waves=" << plan.waves.size() << " lower_bound=" << lower_bound
              << " strategy=" << plan.strategy << " planner_us=" << elapsed << '\n';
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "Scheduler error: " << error.what() << '\n';
    return 1;
  }
}
