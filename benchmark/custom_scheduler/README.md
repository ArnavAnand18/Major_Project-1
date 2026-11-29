# C++ scheduler for vaccine workloads

The planner reads a workload TSV and assigns every transaction to a wave. Each
wave holds up to the requested number of worker slots and respects declared
account accesses. Transactions can share reads. A write conflicts with any
other access to the same account. The `--threads` argument sets the number of
slots available per wave.

## How the policies work

- `fifo` visits jobs in manifest order and puts each in its earliest available wave.
- `legacy` visits jobs in descending order of the original writable-account
  frequency score and uses transaction ID to break ties. The old algorithm and
  this policy agree on the original write-only manifest format.
- `adaptive` starts with FIFO. If FIFO reaches the minimum possible wave count
  implied by worker capacity and account contention, it returns immediately.
  Otherwise it tries the legacy order, then a conflict graph search if there
  is still room for improvement. It keeps the plan with the fewest waves and
  keeps the incumbent on a tie. The graph search is capped at 800 transactions,
  the largest size in the benchmark matrix.

The lower bound is the larger of two quantities: the number of waves needed to
fit all jobs at the worker limit, and the largest per-account bound. An
account's bound is one wave per writer plus enough separate waves to fit all
of its readers. Several overlapping accounts can impose tighter constraints,
so schedules above this bound may still be optimal.

## Research behind the change

- [Conthereum, §§4.2–4.3](https://arxiv.org/html/2504.07280v1) evaluates multiple
  fixed conflict orderings and estimates how long each operation will occupy a
  core. Its constraint solver was too costly for their targeted scheduling
  budget. This project uses a cheap bound to decide when searching for a better
  plan is worthwhile. The current model treats each wave as a unit of work.
- [Brélaz's graph-coloring method](https://doi.org/10.1145/359094.359101)
  prioritizes vertices with the fewest remaining color choices. Here, a vertex
  is a transaction, an edge is a read/write conflict, and a color is a
  capacity-limited wave. The implementation picks transactions blocked in the
  most still-open waves, breaks ties by remaining conflict degree, then uses
  manifest order. Unlike a fixed conflict-frequency score, this priority
  changes as the planner fills waves.
- [Block-STM](https://arxiv.org/abs/2203.06871) shows why the prescribed order
  matters when execution results depend on earlier transactions. These
  workloads model jobs that are ready to execute. A future validator
  experiment must keep application dependencies intact and check committed
  state as well as speed.
- [Agave's Banking Stage scheduler](https://github.com/anza-xyz/agave/blob/master/core/src/banking_stage/transaction_scheduler/greedy_scheduler.rs)
  applies locks and assigns transactions to execution workers. The C++ planner
  results measure offline wave packing. The validator experiment needs its own
  timing and execution evidence.

## Build and run

```bash
c++ -std=c++20 -O2 -Wall -Wextra -Werror \
  benchmark/custom_scheduler/vaccine_scheduler.cpp \
  -o benchmark/custom_scheduler/vaccine_scheduler

benchmark/custom_scheduler/vaccine_scheduler \
  benchmark/results-v3/workload_200_90.tsv /tmp/vaccine-schedule.tsv \
  --threads 8 --policy adaptive
```

The policy defaults to `adaptive`. Input requires `transaction_id` and
`writable_accounts`. Optional `readonly_accounts` and write lists use
pipe-separated account labels. The output preserves the existing TSV columns
used by the TypeScript sender. `conflict_score` retains its original meaning
for all policy outputs so older and newer schedules remain comparable.

## Offline evaluation

```bash
python -m benchmark.custom_scheduler.evaluate \
  --binary benchmark/custom_scheduler/vaccine_scheduler \
  --output benchmark/custom_scheduler/offline-policy-evaluation.csv
```

The [results CSV](offline-policy-evaluation.csv) records 400 workload/worker
cases and 1,200 policy results with three timing trials each. All policies use
the same workload per case. Workloads span 100, 200, 400 and 800 transactions,
0%, 10%, 25%, 50% and 90% grouped transactions, 2, 4, 8, 16 and 32 worker slots,
and two seeds. The existing family groups transactions on one hot batch. The
synthetic mixed-account family places the same percentage in an inventory
account pool with overlapping read and write sets. For that family, the
percentage is the share drawn from the pool. The graph determines how many
pairs actually conflict.

| Workload family | Cases | Fewer waves than legacy | Same waves as legacy | Reached the lower bound |
| --- | ---: | ---: | ---: | ---: |
| Existing single hot batch | 200 | 0 | 200 | 200 |
| Synthetic mixed accounts | 200 | 11 | 189 | 195 |

On one 200-transaction, 90% mixed-account case with 32 worker slots
(seed 20261124), FIFO planned 15 waves, legacy planned 14, and adaptive planned
12. The share of occupied slots increased from 44.6% with legacy to 52.1% with
adaptive. The 95th percentile moved from 10 waves of waiting to 9. Graph search
adds planning cost on these cases, and in 10 mixed-account cases the earliest
quarter of arrivals waited longer on average than under legacy. The policy
targets fewer waves and uses arrival order as a tie-breaker.

Every trial independently verifies transaction coverage, worker capacity and
declared account locks. The CSV includes workload and schedule hashes, each
planner-only timing, and its median. The timer starts after parsing and ends
before writing the schedule. Worker utilization is occupied slots divided by
available wave slots. Wait is the assigned wave minus one because all jobs are
available at the start. These offline measures support a controlled comparison
of policies. Confirmed TPS and actual parallel execution will be measured
inside the validator experiment.
