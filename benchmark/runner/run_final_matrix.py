"""Run the final localnet benchmark matrix with resumable, logged conditions."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOLANA = ROOT / "solana"
MANIFESTS = ROOT / "benchmark" / "results-v3"
RESULTS = ROOT / "benchmark" / "results-v2" / "localnet"
LOGS = RESULTS / "logs"
SCHEDULER = ROOT / "benchmark" / "custom_scheduler" / "vaccine_scheduler"
WALLET = Path(os.environ.get("ANCHOR_WALLET", "~/.config/solana/id.json")).expanduser()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the final three-mode localnet benchmark matrix.")
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 200, 400, 800])
    parser.add_argument("--conflicts", nargs="+", type=int, default=[0, 10, 25, 50, 90])
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials != 3:
        raise SystemExit("The final protocol requires exactly three trials.")

    LOGS.mkdir(parents=True, exist_ok=True)
    environment = {
        **os.environ,
        "NO_DNA": "1",
        "ANCHOR_PROVIDER_URL": "http://127.0.0.1:8899",
        "ANCHOR_WALLET": str(WALLET),
    }
    run(["solana", "cluster-version", "--url", environment["ANCHOR_PROVIDER_URL"]], ROOT, LOGS / "preflight.log", environment)

    conditions = [(size, conflict, trial, mode) for size in args.sizes for conflict in args.conflicts for trial in range(1, 4) for mode in ("serial", "normal", "custom")]
    completed = 0
    for size, conflict, trial, mode in conditions:
        manifest = MANIFESTS / f"workload_{size}_{conflict}.tsv"
        if not manifest.exists():
            raise SystemExit(f"Missing manifest: {manifest}")
        schedule = MANIFESTS / f"custom_{size}_{conflict}_t32.tsv"
        if mode == "custom" and not schedule.exists():
            run([str(SCHEDULER), str(manifest), str(schedule), "--threads", "32"], ROOT, LOGS / f"schedule_{size}_{conflict}.log", environment)

        suffix = {"serial": "s", "normal": "n", "custom": "c"}[mode]
        base_label = f"f{size}c{conflict}r{trial}{suffix}"
        workers = 1 if mode == "serial" else 32
        completed_result = next((path for path in sorted(RESULTS.glob(f"{base_label}*_{mode}_{workers}.json")) if successful(path)), None)
        if completed_result:
            completed += 1
            print(f"[{completed}/{len(conditions)}] skip complete {completed_result.stem}", flush=True)
            continue
        incomplete = [path for path in sorted(RESULTS.glob(f"{base_label}*_{mode}_{workers}.json")) if not successful(path)]
        if incomplete:
            raise SystemExit(f"Existing incomplete result requires inspection: {incomplete[0]}")
        label = fresh_label(base_label)
        result_path = RESULTS / f"{label}_{mode}_{workers}.json"

        print(f"[{completed + 1}/{len(conditions)}] prepare {label}", flush=True)
        run(["npm", "run", "benchmark:prepare", "--", label, str(manifest)], SOLANA, LOGS / f"{label}_prepare.log", environment)
        command = ["npm", "run", "benchmark:run", "--", label, str(manifest), mode, str(workers)]
        if mode == "custom":
            command.append(str(schedule))
        print(f"[{completed + 1}/{len(conditions)}] measure {label}", flush=True)
        run(command, SOLANA, LOGS / f"{label}_run.log", environment)
        if not successful(result_path):
            raise SystemExit(f"Condition did not produce a successful result: {result_path}")
        completed += 1
        print(f"[{completed}/{len(conditions)}] complete {label}", flush=True)

    run(["python3", str(ROOT / "benchmark/runner/summarize_localnet_results.py")], ROOT, LOGS / "summarize.log", environment)
    print(f"Completed all {completed} final conditions.")


def successful(path: Path) -> bool:
    if not path.exists():
        return False
    result = json.loads(path.read_text(encoding="utf-8"))
    return result.get("schemaVersion") == 2 and result.get("status") == "success" and result.get("confirmedCount") == result.get("transactionCount")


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
