"use client";
import { useEffect, useState } from "react";
import { day } from "@/lib/format";

type Row = { key: string; title: string; correct: boolean; miss?: string; recovered?: boolean; detect_s?: number; diagnose_s?: number; resolve_s?: number; tool_calls?: number;
  expected: { category: string }; said?: { category: string; action: string }; checks?: Record<string, boolean> };
type Run = { engine: string; ran_at: string; total: number; correct: number; recovered: number; median_detect_s: number; median_diagnose_s: number; median_resolve_s: number; tokens: number; scenarios: Row[] };

export default function Benchmark() {
  const [runs, setRuns] = useState<Run[] | null>(null);
  useEffect(() => { fetch("/api/benchmark").then((r) => (r.ok ? r.json() : [])).then(setRuns).catch(() => setRuns([])); }, []);
  return (
    <main className="page">
      <h1>Benchmark</h1>
      <p className="lede">Each scenario breaks the running shop for real. A diagnosis counts only when the cause, the exact deploy to blame and the recommended action are all right. After that, the approved fix has to bring the signals back to normal.</p>
      {runs?.length === 0 && <p>No results yet. Run <code>python bench/run.py</code> while the system is up.</p>}
      {runs?.map((r) => (
        <section key={r.engine} className="run">
          <div className="score"><b>{r.correct}/{r.total}</b><h2>{r.engine}</h2></div>
          <p>Median {r.median_detect_s}s to notice, {r.median_diagnose_s}s to diagnose and {r.median_resolve_s}s from alert to recovery. {r.recovered} fixes confirmed by recovery. {r.tokens > 0 && `${r.tokens.toLocaleString()} tokens. `}Ran {day(r.ran_at)}.</p>
          {r.engine === "rules engine" && <p className="note">The rules engine was written with these failures in mind, so this is a baseline for an LLM to be compared with, not a measure of how it handles new failures.</p>}
          <div className="cells">{r.scenarios.map((s) => (
            <div key={s.key} className={s.correct ? "cell" : "cell miss"}>{s.title}
              <span>{s.correct ? `Correct in ${s.diagnose_s}s with ${s.tool_calls} tool calls${s.recovered ? "" : ", but the fix did not hold"}` : s.miss ? `Missed: ${s.miss}` : `Missed: said ${s.said?.category.replaceAll("_", " ")}, expected ${s.expected.category.replaceAll("_", " ")}`}</span></div>))}</div>
        </section>))}
    </main>
  );
}
