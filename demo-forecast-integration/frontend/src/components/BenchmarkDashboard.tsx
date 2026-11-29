import { useEffect, useState } from "react";

const DATA_URL = import.meta.env.BASE_URL + "benchmark-results.json";
const MODES = ["stock", "custom"] as const;
const MODE_LABELS = { stock: "Stock Agave Greedy", custom: "Custom scheduler" };

type Mode = (typeof MODES)[number];
type Measurement = { elapsedMs: number; tps: number; schedulerTimeUs: number | null };
type Comparison = {
  transactions: number;
  conflictPercent: number;
  workers: number;
  sharedBatchTransactions: number;
  customSpeedup: number;
  modes: Record<Mode, Measurement>;
};
type DashboardData = {
  schemaVersion: number;
  transactionsPerRun: number[];
  conflictPercentages: number[];
  workerCounts: number[];
  verifiedModeRuns: number;
  finalizedSubmissions: number;
  trialsPerScheduler: number;
  timings: { pairs: number; customFaster: number; stockFaster: number; medianCustomSpeedup: number };
  comparisons: Comparison[];
};

const integer = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const seconds = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });
const ratio = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 3 });

function formatTime(value: number): string {
  return value >= 1000 ? `${seconds.format(value / 1000)} s` : `${decimal.format(value)} ms`;
}

function formatSchedulerTime(value: number | null): string {
  if (value === null) return "Unavailable";
  return value > 0 && value < 1000 ? `${integer.format(value)} µs` : formatTime(value / 1000);
}

export function BenchmarkDashboard(): React.JSX.Element {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [transactionFilter, setTransactionFilter] = useState<number | null>(null);
  const [conflictFilter, setConflictFilter] = useState<number | null>(null);
  const [workerFilter, setWorkerFilter] = useState<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void fetch(DATA_URL, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Snapshot unavailable (${response.status}).`);
        const snapshot = await response.json() as DashboardData;
        if (snapshot.schemaVersion !== 2 || !snapshot.comparisons?.length) {
          throw new Error("The result snapshot does not contain the verified scheduler comparisons.");
        }
        return snapshot;
      })
      .then(setData)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : "Unable to load benchmark results.");
        }
      });
    return () => controller.abort();
  }, []);

  if (error) {
    return <main className="dashboard-main"><section className="dashboard-error" role="alert"><h1>Benchmark snapshot unavailable</h1><p>{error}</p></section></main>;
  }
  if (!data) {
    return <main className="dashboard-main"><section className="dashboard-loading" role="status">Loading verified benchmark results…</section></main>;
  }

  const transactions = transactionFilter ?? data.transactionsPerRun[0];
  const conflict = conflictFilter ?? data.conflictPercentages[0];
  const workers = workerFilter ?? data.workerCounts[0];
  const byWorker = data.comparisons.filter((row) => row.transactions === transactions && row.conflictPercent === conflict);
  const selected = byWorker.find((row) => row.workers === workers);
  if (!selected) {
    return <main className="dashboard-main"><section className="dashboard-error" role="alert"><h1>Benchmark pair unavailable</h1><p>The snapshot is missing this workload and worker count.</p></section></main>;
  }

  const byConflict = data.comparisons.filter((row) => row.transactions === transactions && row.workers === workers);
  const maxElapsed = Math.max(...byConflict.flatMap((row) => MODES.map((mode) => row.modes[mode].elapsedMs)));
  const maxSchedulerTime = Math.max(0, ...MODES.map((mode) => selected.modes[mode].schedulerTimeUs ?? 0));
  const elapsedChange = 100 * (selected.modes.custom.elapsedMs / selected.modes.stock.elapsedMs - 1);
  const elapsedChangeLabel = elapsedChange === 0
    ? "Same confirmation time"
    : `${decimal.format(Math.abs(elapsedChange))}% ${elapsedChange < 0 ? "shorter" : "longer"} confirmation time`;

  return (
    <main className="dashboard-main">
      <header className="dashboard-hero">
        <div>
          <p className="eyebrow">Private Solana localnet</p>
          <h1>Transaction scheduling benchmark</h1>
          <p>Stock Agave Greedy and the custom Rust scheduler processed matched vaccine supply-chain workloads inside the validator.</p>
        </div>
        <aside className="dataset-stamp" aria-label="Benchmark coverage">
          <strong>{integer.format(data.timings.pairs)}</strong>
          <span>verified scheduler pairs</span>
          <small>{integer.format(data.finalizedSubmissions)} finalized submissions across {integer.format(data.verifiedModeRuns)} runs</small>
        </aside>
      </header>

      <section className="dashboard-controls" aria-label="Result filters">
        <label>Transactions
          <select value={transactions} onChange={(event) => setTransactionFilter(Number(event.target.value))}>
            {data.transactionsPerRun.map((value) => <option key={value} value={value}>{value} transactions</option>)}
          </select>
        </label>
        <label>Conflict level
          <select value={conflict} onChange={(event) => setConflictFilter(Number(event.target.value))}>
            {data.conflictPercentages.map((value) => <option key={value} value={value}>{value}% conflict</option>)}
          </select>
        </label>
        <label>Execution workers
          <select value={workers} onChange={(event) => setWorkerFilter(Number(event.target.value))}>
            {data.workerCounts.map((value) => <option key={value} value={value}>{value} workers</option>)}
          </select>
        </label>
        <p>{selected.sharedBatchTransactions} of {transactions} transactions share a batch account.</p>
      </section>

      <section className="dashboard-kpis" aria-label="Selected confirmation results">
        {MODES.map((mode) => (
          <article className={mode === "custom" ? "accent" : undefined} key={mode}>
            <span>{MODE_LABELS[mode]}</span>
            <strong>{formatTime(selected.modes[mode].elapsedMs)}</strong>
            <small>{decimal.format(selected.modes[mode].tps)} TPS</small>
          </article>
        ))}
        <article className={elapsedChange < 0 ? "positive" : elapsedChange > 0 ? "neutral" : undefined}>
          <span>Custom speedup</span>
          <strong>{ratio.format(selected.customSpeedup)}×</strong>
          <small>{elapsedChangeLabel}</small>
        </article>
        <article>
          <span>Faster confirmations across all pairs</span>
          <strong>{data.timings.customFaster} custom · {data.timings.stockFaster} stock</strong>
          <small>{ratio.format(data.timings.medianCustomSpeedup)}× median custom speedup</small>
        </article>
      </section>

      <section className="dashboard-grid">
        <article className="dashboard-card">
          <div className="card-heading"><h2>Confirmation time by conflict level</h2></div>
          <p className="benchmark-chart-context">{transactions} transactions · {workers} workers</p>
          <div className="conflict-chart">
            {byConflict.map((row) => (
              <div className="conflict-group" key={row.conflictPercent}>
                <div className="conflict-bars" aria-hidden="true">
                  {MODES.map((mode) => (
                    <span key={mode} className={`conflict-bar ${mode}`}
                      style={{ height: `${row.modes[mode].elapsedMs / maxElapsed * 100}%` }} />
                  ))}
                </div>
                <strong>{row.conflictPercent}%</strong>
                <small>{MODES.map((mode) => <span key={mode} title={MODE_LABELS[mode]}>{formatTime(row.modes[mode].elapsedMs)}</span>)}</small>
              </div>
            ))}
          </div>
          <div className="legend">
            {MODES.map((mode) => <span key={mode}><i className={`legend-dot ${mode}`} />{MODE_LABELS[mode]}</span>)}
          </div>
        </article>

        <article className="dashboard-card" aria-labelledby="benchmark-scheduler-time">
          <div className="card-heading"><h2 id="benchmark-scheduler-time">Scheduler call time</h2></div>
          <div className="timing-list">
            {MODES.map((mode) => {
              const duration = selected.modes[mode].schedulerTimeUs;
              return (
                <div className="timing-row" key={mode}>
                  <span>{MODE_LABELS[mode]}</span>
                  <div className="bar-track" aria-hidden="true">
                    {duration !== null && maxSchedulerTime > 0 && (
                      <span className={`metric-bar ${mode}`} style={{ width: `${duration / maxSchedulerTime * 100}%` }} />
                    )}
                  </div>
                  <strong>{formatSchedulerTime(duration)}</strong>
                </div>
              );
            })}
          </div>
          <p className="card-note">This totals time inside scheduler calls in the slots that contain the workload, including idle calls. Confirmation time measures the full interval from first submission to observing every transaction confirmed.</p>
        </article>
      </section>

      <section className="dashboard-card worker-card" aria-labelledby="benchmark-worker-sweep">
        <div className="card-heading"><h2 id="benchmark-worker-sweep">Execution worker comparison</h2></div>
        <p className="benchmark-chart-context">{transactions} transactions · {conflict}% conflict</p>
        <div className="worker-table-wrap" role="region" aria-labelledby="benchmark-worker-sweep" tabIndex={0}>
          <table>
            <thead>
              <tr><th scope="col">Workers</th><th scope="col">Stock Agave Greedy</th><th scope="col">Custom scheduler</th><th scope="col">Custom speedup</th></tr>
            </thead>
            <tbody>
              {byWorker.map((row) => (
                <tr key={row.workers} className={row.workers === workers ? "selected-worker" : undefined}>
                  <th scope="row">{row.workers}{row.workers === workers && <small className="benchmark-cell-note">Selected</small>}</th>
                  {MODES.map((mode) => (
                    <td key={mode}>{formatTime(row.modes[mode].elapsedMs)} <small className="benchmark-cell-note">{decimal.format(row.modes[mode].tps)} TPS</small></td>
                  ))}
                  <td>{ratio.format(row.customSpeedup)}×</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="dashboard-card methodology-card">
        <div><h2>How to read the results</h2></div>
        <ul>
          <li>Both schedulers in a pair used the same signed transactions, starting ledger state, and worker count. Their finalized records matched.</li>
          <li>Custom speedup divides stock confirmation time by custom confirmation time. Above 1× means custom confirmed faster in that pair.</li>
          <li>Each configuration had {data.trialsPerScheduler} trial per scheduler on private localnet. Client batching and ledger retention varied across some configurations. Interpret the timings within each matched pair.</li>
        </ul>
        <p className="snapshot-meta"><a href={DATA_URL} download="benchmark-results.json">Download verified measurements (JSON)</a></p>
      </section>
    </main>
  );
}
