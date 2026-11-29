# Localnet vaccine-transaction benchmark protocol

## Scope

This is a controlled **localnet end-to-end submission benchmark**. It measures
the client-observed time from starting a measured workload until all its real
vaccine-program transactions receive `confirmed` status. It does not measure
Solana's internal Sealevel scheduler time and does not replace Sealevel.

## Fixed workload

Generate one fixed-seed manifest for every required combination:

- Transactions: 100, 200, 400, 800
- Batch-write conflict: 0%, 10%, 25%, 50%, 90%
- Real instructions: temperature checkpoint, custody transfer, vial opening,
  and dose consumption

Each measured transaction has its own temporary fee payer. This prevents fee
payment accounts from creating artificial write conflicts. The declared
writable-account list mirrors Anchor mutability and is used only by the custom
host-side planner.

## Execution modes

- `serial`, 1 worker: submit and confirm one transaction before starting the
  next. This is a submission baseline; it does not disable Sealevel.
- `normal`, 32 workers: concurrent submission without a custom schedule.
- `custom`, 32 workers: the same manifest, passed through the C++
  conflict-aware submission planner. It creates ordered, conflict-free host
  submission waves. The validator still uses ordinary Sealevel behaviour.

Run each final condition three times using a fresh prepared on-chain state and
a unique run label. Setup transactions are simulated and confirmed before the
measured interval and are excluded from timing.

## Measurements and reporting

Every successful schema-v2 result saves the manifest hash, program and
validator identity, mode, workers, success/failure counts, complete
transaction signatures, total end-to-end elapsed time, throughput, mean
confirmation time, and median confirmation time. The summary tool accepts
only these complete schema-v2 results.

Report these distinct measures:

```text
normal speedup over serial        = median(serial total time) / median(normal-32 total time)
custom-32 speedup over serial     = median(serial total time) / median(custom-32 total time)
custom-32 improvement over normal = median(normal-32 total time) / median(custom-32 total time)
```

The focused custom worker sweep (2, 4, 8, 16, 32) is separate tuning evidence.
Do not compare a custom run with 4 workers to a normal run with 32 workers as
proof that the scheduling algorithm alone is better.

## Commands

From the project root, generate deterministic manifests once:

```bash
PYTHONPATH=. .venv/bin/python -m benchmark.runner.run_comparison --output benchmark/results-v3
g++ -std=c++20 -O2 -Wall -Wextra -Werror benchmark/custom_scheduler/vaccine_scheduler.cpp -o benchmark/custom_scheduler/vaccine_scheduler
```

After localnet is running and the Anchor program has been deployed, initialise
or reuse disposable benchmark identities:

```bash
cd solana
ANCHOR_PROVIDER_URL=http://127.0.0.1:8899 ANCHOR_WALLET="$HOME/.config/solana/id.json" npm run benchmark:setup
```

For each trial, use a new run label. Example for 100 transactions at 90%
conflict:

```bash
cd solana
../benchmark/custom_scheduler/vaccine_scheduler ../benchmark/results-v3/workload_100_90.tsv ../benchmark/results-v3/custom_100_90_t32.tsv --threads 32
ANCHOR_PROVIDER_URL=http://127.0.0.1:8899 ANCHOR_WALLET="$HOME/.config/solana/id.json" npm run benchmark:prepare -- s100c90r1-serial ../benchmark/results-v3/workload_100_90.tsv
ANCHOR_PROVIDER_URL=http://127.0.0.1:8899 ANCHOR_WALLET="$HOME/.config/solana/id.json" npm run benchmark:run -- s100c90r1-serial ../benchmark/results-v3/workload_100_90.tsv serial 1
```

Prepare a fresh run label for normal and custom modes as well; no prepared
condition may be reused. Then aggregate only new schema-v2 runs:

```bash
cd solana
npm run benchmark:summarize
```
