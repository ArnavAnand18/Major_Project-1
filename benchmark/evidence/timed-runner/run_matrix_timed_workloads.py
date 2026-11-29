# SPDX-License-Identifier: Apache-2.0
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, Request, build_opener

fork = Path.cwd()
assert subprocess.check_output(["git", "branch", "--show-current"], text=True).strip() == "cpp-scheduler-local"
staging = Path(__file__).parent
results = fork / "results"
bootstrap = json.loads((results / "native-benchmark-200/benchmark-bootstrap-finalized.json").read_text())
assert bootstrap["status"] == "finalized"
identical = {"genesisHash": bootstrap["genesisHash"]}
mint = bootstrap["feePayer"]
binary = results / "rust-local-solana-test-validator"
assert binary.is_file()
os.umask(0o077)
env = {key: value for key, value in os.environ.items() if not key.startswith("AGAVE_BENCHMARK_")}
env.pop("SOLANA_METRICS_CONFIG", None)
env.update(NO_DNA="1", RUST_LOG="solana_core::banking_stage=info,solana_core::validator=info,solana_metrics::metrics=info,warn")
opener = build_opener(ProxyHandler({}))


# Replay this short ledger from its genesis and recorded blocks. The
# source snapshot and account caches are only startup accelerators.
def is_startup_cache(name):
    return name in {"accounts", "snapshots"} or (
        name.startswith(("snapshot-", "incremental-snapshot-")) and ".tar." in name
    )


def ledger_identity(ledger):
    digest = sha256()
    count = 0
    inputs = [item for child in ledger.iterdir() if not is_startup_cache(child.name)
              for item in (child, *child.rglob("*"))]
    for item in sorted(inputs):
        if item.is_symlink():
            raise RuntimeError(f"Unexpected link in portable ledger input: {item.relative_to(ledger)}")
        if item.is_file():
            digest.update(str(item.relative_to(ledger)).encode() + b"\0")
            file_hash = sha256()
            with item.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    file_hash.update(chunk)
            digest.update(file_hash.digest())
            count += 1
    return count, digest.hexdigest()


def rpc(endpoint, method, params=()):
    request = Request(endpoint, json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params
    }).encode(), {"Content-Type": "application/json"})
    with opener.open(request, timeout=2) as response:
        payload = json.load(response)
        return payload.get("result")


def run_mode(run, workers, mode, port, port_range, starting_ledger, baseline, last_setup_slot,
             size, conflict, review_sha, first_mode):
    with tempfile.TemporaryDirectory(prefix=f"{mode}-ledger-", dir=run) as runtime:
        return run_validator(run, workers, mode, port, port_range, starting_ledger, baseline, last_setup_slot,
                             size, conflict, review_sha, first_mode, Path(runtime) / "ledger")


def run_validator(run, workers, mode, port, port_range, starting_ledger, baseline, last_setup_slot,
                  size, conflict, review_sha, first_mode, ledger):
    endpoint = f"http://127.0.0.1:{port}"
    assert (baseline / "genesis.bin").is_file() and (baseline / "rocksdb").is_dir()
    shutil.copytree(baseline, ledger, ignore=lambda directory, names:
        [name for name in names if is_startup_cache(name)] if Path(directory) == baseline else ())
    if ledger_identity(ledger) != starting_ledger:
        raise RuntimeError("The copied ledger differs from the starting fixture.")
    config = run / f"{mode}-cli.yml"
    config.write_text(
        f"json_rpc_url: {endpoint}\nwebsocket_url: ''\n"
        f"keypair_path: '{run / 'unused-key.json'}'\naddress_labels: {{}}\ncommitment: confirmed\n"
    )
    command = [
        str(binary), "--config", str(config), "--ledger", str(ledger), "--bind-address", "127.0.0.1",
        "--limit-ledger-size", "1000000",
        "--rpc-port", str(port), "--faucet-port", str(port + 20), "--gossip-port", str(port + 21),
        "--dynamic-port-range", port_range, "--mint", mint, "--log",
    ]
    mode_env = {**env, "AGAVE_BENCHMARK_EXECUTION_WORKERS": str(workers)}
    if mode == "custom":
        mode_env["AGAVE_BENCHMARK_RUST_SCHEDULER"] = "1"
    log = run / f"{mode}.log"
    with log.open("wb") as output:
        process = subprocess.Popen(command, env=mode_env, stdout=output, stderr=subprocess.STDOUT)
        try:
            first_slot = None
            for _ in range(270):
                if process.poll() is not None:
                    raise RuntimeError(f"{mode} exited: {process.returncode}")
                try:
                    slot = rpc(endpoint, "getSlot", [{"commitment": "finalized"}])
                    if isinstance(slot, int) and slot >= last_setup_slot:
                        if first_slot is None:
                            first_slot = slot
                        elif slot >= first_slot + 4 and rpc(endpoint, "getHealth") == "ok":
                            break
                except (OSError, ValueError):
                    pass
                time.sleep(0.3)
            else:
                raise RuntimeError(f"{mode} failed to replay and advance the ledger")
            actual_genesis = rpc(endpoint, "getGenesisHash")
            assert actual_genesis == identical["genesisHash"]
            for _ in range(40):
                if process.poll() is not None:
                    raise RuntimeError(f"{mode} exited before the scheduler started")
                lines = log.read_text(errors="replace")
                workers_started = f"Banking Stage benchmark execution workers: {workers}" in lines
                custom_started = "Banking Stage using the native custom scheduler" in lines
                if workers_started and custom_started == (mode == "custom"):
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError(f"The expected {mode} scheduler did not start")
            assert "block-production-method: central-scheduler-greedy" in lines
            assert "Banking Stage using C++ scheduling policy" not in lines
            print(f"{mode}: {workers} execution workers, finalized slots {first_slot} to {slot}", flush=True)
            report = subprocess.run(
                ["node", str(staging / "run_matrix_timed_profile.cjs"), "run-reviewed-matrix-profile",
                 mode, str(run), str(workers), str(size), str(conflict), review_sha, first_mode],
                env=mode_env, capture_output=True, text=True, timeout=190,
            )
            (run / f"{mode}-submission.log").write_text(report.stderr)
            if report.returncode != 0:
                raise RuntimeError(f"{mode} run failed: {report.stderr}")
            result = json.loads(report.stdout)
            print(f"{size} transactions / {conflict}% conflict, {mode}, {workers} workers: {result['confirmed']} confirmed in {result['elapsedMs']:.2f} ms", flush=True)
            return {
                "endpoint": endpoint, "workers": workers, "version": rpc(endpoint, "getVersion"),
                "firstFinalizedSlot": first_slot, "lastStartingFinalizedSlot": slot,
                "benchmark": result,
            }
        except subprocess.CalledProcessError as error:
            print(error.stderr, flush=True)
            raise
        except (RuntimeError, AssertionError):
            print("\n".join(log.read_text(errors="replace").splitlines()[-16:]), flush=True)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def measure_pair(run, workers, mode_settings, starting, baseline, last_slot, size, conflict, case, review_sha):
    modes = {}
    failures = {}
    for mode, port, dynamic_ports in mode_settings:
        try:
            metadata = run_mode(run, workers, mode, port, dynamic_ports, starting, baseline, last_slot,
                                size, conflict, review_sha, mode_settings[0][0])
            report = json.loads((run / f"{mode}.json").read_text())
            assert metadata["benchmark"]["confirmed"] == report["confirmed"] == report["finalized"] == size
            metrics = {}
            for line in (run / f"{mode}.log").read_text(errors="replace").splitlines():
                if "datapoint: banking_stage_scheduler_slot_timing " not in line:
                    continue
                slot = re.search(r"\bslot=(\d+)i", line)
                elapsed = re.search(r"\bschedule_time_us=(\d+)i", line)
                if slot and elapsed:
                    metrics[int(slot.group(1))] = int(elapsed.group(1))
            relevant = range(report["firstTransactionSlot"], report["lastTransactionSlot"] + 1)
            scheduler = {
                "availableSlots": [slot for slot in relevant if slot in metrics],
                "missingSlots": [slot for slot in relevant if slot not in metrics],
                "slotScheduleTimeUs": {slot: metrics[slot] for slot in relevant if slot in metrics},
                "totalScheduleTimeUs": None,
                "definition": "Agave scheduler call time on the slots spanning the first through last workload transaction, including idle calls.",
            }
            if not scheduler["missingSlots"]:
                scheduler["totalScheduleTimeUs"] = sum(scheduler["slotScheduleTimeUs"].values())
            modes[mode] = {
                "workers": metadata["workers"], "validatorVersion": metadata["version"],
                "confirmed": report["confirmed"], "finalized": report["finalized"],
                "elapsedMs": report["elapsedMs"], "tps": report["tps"],
                "firstTransactionSlot": report["firstTransactionSlot"], "lastTransactionSlot": report["lastTransactionSlot"],
                "scheduler": scheduler,
                "signatureSlots": sorted({tx["slot"] for tx in report["transactions"]}),
                "rawReport": f"{mode}.json",
            }
        except (RuntimeError, AssertionError, subprocess.TimeoutExpired, OSError) as error:
            failures[mode] = str(error)
            print(f"{mode} could not be verified: {error}", flush=True)

    assert ledger_identity(baseline) == starting
    comparison = {
        "status": "incomplete", "portableLedgerSha256": starting[1],
        "workers": workers, "modeOrder": [mode for mode, _, _ in mode_settings],
         "transactionsPerRun": size, "conflictPercent": conflict, "sharedBatchTransactions": case["hotTransactions"],
        "conflictPairs": case["conflictPairs"],
        "modes": modes, "failures": failures, "customSpeedup": None,
    }
    if len(modes) == 2:
        stock = json.loads((run / "stock.json").read_text())
        custom = json.loads((run / "custom.json").read_text())
        matching = {
            "signedBytes": stock["wireSetSha256"] == custom["wireSetSha256"],
            "validatorVersion": modes["stock"]["validatorVersion"] == modes["custom"]["validatorVersion"],
            "clientBatching": all(item["maxConcurrentRpcBatches"] == 4 and item["submitBatchSize"] == 16
                                  and item["confirmationPollMilliseconds"] == 50 for item in (stock, custom)),
            "startingState": stock["startState"] == custom["startState"],
            "batchAndInventoryState": stock["finalBatches"] == custom["finalBatches"],
            "checkpointAndVialRecords": stock["artifacts"] == custom["artifacts"],
            "signedOutcomes": len(stock["transactions"]) == len(custom["transactions"]) == size and all(
                {key: value for key, value in first.items() if key != "slot"} ==
                {key: value for key, value in second.items() if key != "slot"}
                for first, second in zip(stock["transactions"], custom["transactions"])
            ),
        }
        comparison["matching"] = matching
        if all(matching.values()):
            comparison["status"] = "verified"
            comparison["customSpeedup"] = stock["elapsedMs"] / custom["elapsedMs"]
        else:
            comparison["status"] = "post_state_mismatch"

    with (run / "comparison.json").open("x") as output:
        json.dump(comparison, output, indent=2)
        output.write("\n")
    print(f"Saved {run / 'comparison.json'}", flush=True)
    return comparison


if len(sys.argv) != 3 or sys.argv[1] != "execute-reviewed-matrix-workloads":
    raise SystemExit("Use execute-reviewed-matrix-workloads with the approved review digest.")
review_sha = sys.argv[2]
assert re.fullmatch(r"[0-9a-f]{64}", review_sha)
assert staging.parent == results and staging.name.startswith("penta-matrix-workload-review-")
review_bytes = (staging / "workload-preflight.json").read_bytes()
assert sha256(review_bytes).hexdigest() == review_sha
review = json.loads(review_bytes)
assert not review["transactionsSubmitted"] and not review["signaturesCreated"] 
assert review["profilesVerified"] == len(review["profiles"]) == 2
assert review["simulatedWorkloadTransactions"] == 500
assert review["schedulerPairsReady"] == 10 and review["plannedSubmissions"] == 5000
worker_counts = [2, 4, 8, 16, 32]
assert review["workerCounts"] == worker_counts
assert re.fullmatch(r"penta-matrix-handoff-run-[A-Za-z0-9_-]+", review["handoffRun"])
assert review["verifiedSetupReport"] == "setup-verified.json"
setup_proof = (results / review["handoffRun"] / review["verifiedSetupReport"]).read_bytes()
assert sha256(setup_proof).hexdigest() == review["verifiedSetupSha256"]
setup = json.loads(setup_proof)
assert setup["profilesFinalized"] == 2 and setup["finalizedSetupTransactions"] == 452 and not setup["failures"]
sources = {(row["transactions"], row["conflictPercent"]): row for row in setup["profiles"]}
assert len(sources) == 2
assert sum(row["totalDebitLamportsPerRun"] for row in review["profiles"]) * 10 == review["totalDebitLamportsAllRuns"]
assert sum(row["totalFeesLamportsPerRun"] for row in review["profiles"]) * 10 == review["totalFeesLamportsAllRuns"]

staged = []
for selected in review["profiles"]:
    size, conflict = selected["transactions"], selected["conflictPercent"]
    assert size in {100, 400} and conflict == 10
    name = f"profile-{size}-{conflict}"
    assert selected["report"] == f"{name}/workload-preflight.json"
    receipts = (staging / selected["report"]).read_bytes()
    assert sha256(receipts).hexdigest() == selected["reportSha256"]
    profile = json.loads(receipts)
    assert not profile["signaturesCreated"] and not profile["transactionsSubmitted"]
    case = profile["preflight"]
    assert case["genesisHash"] == identical["genesisHash"]
    assert len(case["reports"]) == size
    assert case["totalDebitLamportsPerRun"] == selected["totalDebitLamportsPerRun"]
    assert case["totalFeesLamportsPerRun"] == selected["totalFeesLamportsPerRun"]
    source = sources[(size, conflict)]
    assert re.fullmatch(r"penta-matrix-handoff-run-[A-Za-z0-9_-]+", source["sourceRun"])
    assert source["ledger"] == f"{name}/stock" and source["report"] == f"{name}/setup-finalized.json"
    baseline = results / source["sourceRun"] / source["ledger"]
    origin_bytes = (results / source["sourceRun"] / source["report"]).read_bytes()
    assert sha256(origin_bytes).hexdigest() == source["reportSha256"] == profile["sourceSetupSha256"]
    origin = json.loads(origin_bytes)
    assert origin["genesisHash"] == identical["genesisHash"]
    last_slot = max(row["slot"] for row in origin["transactions"])
    starting = ledger_identity(baseline)
    assert starting == (profile["portableLedgerFileCount"], profile["portableLedgerSha256"])
    staged.append((name, size, conflict, baseline, last_slot, starting, case))

stock = ("stock", 10899, "11050-11110")
custom = ("custom", 10999, "11130-11190")
root = Path(tempfile.mkdtemp(prefix="penta-matrix-workload-run-", dir=results))
print(root, flush=True)
reports = []
for index, (name, size, conflict, baseline, last_slot, starting, case) in enumerate(staged):
    profile_dir = root / name
    profile_dir.mkdir()
    for worker_index, workers in enumerate(worker_counts):
        run = profile_dir / f"workers-{workers}"
        run.mkdir()
        if worker_index and not (profile_dir / "shared-signed-workload.json").is_file():
            print(f"Skipping remaining pairs for {name} because the common workload is missing.", flush=True)
            break
        modes = (stock, custom) if (index + worker_index) % 2 == 0 else (custom, stock)
        result = measure_pair(run, workers, modes, starting, baseline, last_slot, size, conflict, case, review_sha)
        reports.append({"transactions": size, "conflictPercent": conflict, "workers": workers,
                        "status": result["status"], "customSpeedup": result["customSpeedup"],
                        "report": f"{name}/workers-{workers}/comparison.json"})
summary = {"workloadReviewSha256": review_sha, "expectedPairs": 10, "attemptedPairs": len(reports),
           "verifiedPairs": sum(row["status"] == "verified" for row in reports), "pairs": reports,
           "elapsedTimeDefinition": "Wall time from first submission through observing all signatures confirmed.",
           "singleTrialPerMode": True}
with (root / "matrix-comparison.json").open("x") as output:
    json.dump(summary, output, indent=2)
    output.write("\n")
print(f"Saved {root / 'matrix-comparison.json'}", flush=True)
if summary["verifiedPairs"] != 10:
    raise SystemExit("One or more scheduler comparisons could not be verified.")
