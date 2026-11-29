# AI-Enabled Pentavalent Vaccine Supply Chain

A local Solana prototype for vaccine-batch verification, stock traceability, and AI-assisted planning. The project also compares the stock Agave Greedy scheduler with a custom Rust scheduler in the same validator.

## Project layout

- [Integrated demo](demo-forecast-integration/) contains the React frontend, FastAPI backend, PostgreSQL migrations, AI code, and benchmark dashboard.
- [Solana program](solana/) contains the Anchor instructions, client scripts, and contract tests.
- [AI experiments](ai/) and [datasets](data/) contain the forecasting, anomaly detection, and redistribution experiments. The HMIS data contains reported aggregate counts. The centre and transfer fixtures are synthetic.
- [Scheduler evidence](benchmark/evidence/) contains the Agave integration patch, upstream license, base commit, timing harness, and result tables. The [benchmark manifest](benchmark/agave-fork/results/scheduler-benchmark-complete.json) links 60 matched comparisons and 120 individual run reports.

## Run the demo

Use a local Solana validator and disposable local wallet keys. Install a compatible Solana CLI and Anchor toolchain, Node.js, Python, and PostgreSQL. Set up a local development database and a separate test database. Copy the environment example to the integrated demo directory as .env and set your local database password and validator URL.

~~~sh
python3 -m venv .venv
.venv/bin/pip install -r demo-forecast-integration/requirements.lock
npm --prefix solana ci
npm --prefix demo-forecast-integration/frontend ci
cp demo-forecast-integration/.env.example demo-forecast-integration/.env
~~~

Follow the [verification runbook](VERIFICATION-DEMO.md) to build the program, start the validator, enrol the demo actors, and try council approval and distributor receipt. See the [forecast and anomaly runbook](demo-forecast-integration/FORECAST-DEMO.md) for the API and AI views.

To regenerate the saved demo models before using the AI fallback or synthetic redistribution views, run from the repository root:

~~~sh
cd demo-forecast-integration
PYTHONPATH=. ../.venv/bin/python -m ai.src.anomaly.localnet_transfer
PYTHONPATH=. ../.venv/bin/python -m ai.src.forecasting --source data/forecasting_large --output ai/artifacts/forecasting_large
~~~

## Scheduler study

The paired benchmark compares both modes under the same signed local workloads. Stock was faster in 32 conditions and custom in 28. The median stock-to-custom confirmation-time ratio was 0.980×. Each condition has one run per mode.

The native Rust and C++ scheduler changes are in the [integration patch](benchmark/evidence/agave-project-integration.patch). To build them, use a separate local checkout of [Agave](https://github.com/anza-xyz/agave) at the commit recorded in [source provenance](benchmark/evidence/agave-source-provenance.json), apply the patch, and build the modified validator. The saved timing harness expects prepared local ledgers and signed local workloads. Use the included reports to review the results without starting a validator.

This project is a demonstration. On-chain records show which claims and decisions were recorded. The verification workflow also requires reviewers to check the actual evidence.
