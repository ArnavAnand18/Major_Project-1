"""Run the focused custom-scheduler worker-count sweep on localnet."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOLANA = ROOT / "solana"
MANIFEST = ROOT / "benchmark/results-v3/workload_200_90.tsv"
RESULTS = ROOT / "benchmark/results-v2/localnet"
LOGS = RESULTS / "logs"
SCHEDULER = ROOT / "benchmark/custom_scheduler/vaccine_scheduler"
WALLET = Path(os.environ.get("ANCHOR_WALLET", "~/.config/solana/id.json")).expanduser()
WORKER_COUNTS = (2, 4, 8, 16)


def main() -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    environment = {
        **os.environ,
        "NO_DNA": "1",
        "ANCHOR_PROVIDER_URL": "http://127.0.0.1:8899",
        "ANCHOR_WALLET": str(WALLET),
    }
    run(["solana", "cluster-version", "--url", environment["ANCHOR_PROVIDER_URL"]], ROOT, LOGS / "worker-sweep-preflight.log", environment)

    completed = 0
    for workers in WORKER_COUNTS:
        schedule = ROOT / f"benchmark/results-v3/custom_200_90_t{workers}.tsv"
        if not schedule.exists():
            run([str(SCHEDULER), str(MANIFEST), str(schedule), "--threads", str(workers)], ROOT, LOGS / f"worker-sweep-schedule-{workers}.log", environment)

        base_label = f"fw200c90t{workers}r1"
        existing = next((path for path in sorted(RESULTS.glob(f"{base_label}*_custom_{workers}.json")) if successful(path)), None)
        if existing:
            completed += 1
            print(f"[{completed}/4] skip complete {existing.stem}", flush=True)
            continue

        label = fresh_label(base_label)
        result_path = RESULTS / f"{label}_custom_{workers}.json"
        print(f"[{completed + 1}/4] prepare {label}", flush=True)
        run(["npm", "run", "benchmark:prepare", "--", label, str(MANIFEST)], SOLANA, LOGS / f"{label}_prepare.log", environment)
        print(f"[{completed + 1}/4] measure {label}", flush=True)
        run(["npm", "run", "benchmark:run", "--", label, str(MANIFEST), "custom", str(workers), str(schedule)], SOLANA, LOGS / f"{label}_run.log", environment)
        if not successful(result_path):
            raise SystemExit(f"Worker sweep did not produce a successful result: {result_path}")
        completed += 1
        print(f"[{completed}/4] complete {label}", flush=True)

    run(["python3", str(ROOT / "benchmark/runner/summarize_localnet_results.py")], ROOT, LOGS / "worker-sweep-summarize.log", environment)
    print(f"Completed all {completed} worker-count conditions.", flush=True)


def successful(path: Path) -> bool:
    if not path.exists():
        return False
    result = json.loads(path.read_text(encoding="utf-8"))
    return (
        result.get("schemaVersion") == 2
        and result.get("status") == "success"
        and result.get("confirmedCount") == result.get("transactionCount")
        and result.get("failedCount") == 0
    )


def fresh_label(base: str) -> str:
    for attempt in range(100):
        label = base if attempt == 0 else f"{base}x{attempt}"
        if not any(LOGS.glob(f"{label}_*.log")) and not any(RESULTS.glob(f"{label}_*.json")):
            return label
    raise SystemExit(f"No unused retry label remains for {base}")


def run(command: list[str], cwd: Path, log: Path, environment: dict[str, str]) -> None:
    with log.open("w", encoding="utf-8") as output:
        completed = subprocess.run(command, cwd=cwd, env=environment, stdout=output, stderr=subprocess.STDOUT, text=True)
    if completed.returncode != 0:
        tail = "\n".join(log.read_text(encoding="utf-8").splitlines()[-30:])
        raise SystemExit(f"Command failed ({completed.returncode}): {' '.join(command)}\n{tail}")


if __name__ == "__main__":
    main()
