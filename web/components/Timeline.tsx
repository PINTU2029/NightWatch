"use client";
import { BookOpen, Check, CircleAlert, ClipboardList, Code, CreditCard, Database, FileDiff, HardDrive, LineChart, Radar, Rocket, ScrollText, ShieldAlert, Users, Workflow } from "lucide-react";
import { useEffect, useState } from "react";
import { clock } from "@/lib/format";
import type { Step } from "@/lib/types";
import Diff from "./Diff";

export const TOOL: Record<string, [string, typeof Radar]> = {
  service_overview: ["Compared all signals", Radar], get_metric: ["Read a metric", LineChart], query_logs: ["Searched the logs", ScrollText],
  recent_deploys: ["Listed recent deploys", Rocket], get_deploy_diff: ["Read a diff", FileDiff], read_code: ["Read code", Code],
  explain_query: ["Asked for the query plan", Workflow], inspect_database: ["Inspected the database", Database], check_payments: ["Checked payments", CreditCard],
  disk_usage: ["Measured the disk", HardDrive], traffic_by_client: ["Counted traffic by client", Users], search_knowledge: ["Searched runbooks", BookOpen],
};
const MARK: Record<string, typeof Radar> = { alert: CircleAlert, note: ShieldAlert, rejected: ShieldAlert, action: Check, recovered: Check };

function Output({ raw }: { raw: string }) {
  let data: any = null;
  try { data = JSON.parse(raw); } catch { /* truncated output is shown as text */ }
  if (data?.diff) return <Diff text={data.diff} />;
  const text = data?.plan ? data.plan.join("\n") : data?.source ?? (data ? JSON.stringify(data, null, 2) : raw);
  return <pre>{text}</pre>;
}

/** Types the newest thought out while the investigation is live. Older ones and replays show at once. */
export function Thought({ text, typed }: { text: string; typed: boolean }) {
  const [n, setN] = useState(typed ? 0 : text.length);
  useEffect(() => {
    if (!typed || matchMedia("(prefers-reduced-motion: reduce)").matches) return setN(text.length);
    const t = setInterval(() => setN((x) => { if (x >= text.length) clearInterval(t); return x + 3; }), 16);
    return () => clearInterval(t);
  }, [text, typed]);
  return <p aria-label={text}><span aria-hidden>{text.slice(0, n)}{n < text.length && <i className="caret" />}</span></p>;
}

export default function Timeline({ steps, live }: { steps: Step[]; live?: boolean }) {
  const results = new Map(steps.filter((s) => s.kind === "tool_result").map((s) => [s.payload.id, s.payload]));
  const newest = steps.filter((s) => s.kind === "thought").at(-1)?.seq;
  return (
    <ol className="timeline">
      {steps.map((s) => {
        const p = s.payload;
        if (s.kind === "tool_result" || s.kind === "report") return null;
        if (s.kind === "tool_call") {
          const r = results.get(p.id), [verb, Icon] = TOOL[p.tool] ?? [p.tool, ClipboardList];
          const arg = Object.values(p.args ?? {}).filter((v) => v !== "").join(", ");
          return (
            <li key={s.seq} className="tool" id={`step-${p.id}`}>
              <span className="pin"><Icon size={15} aria-hidden /></span>
              <details>
                <summary><span className="tid">{p.id}</span><span className="verb">{verb}</span>{arg && <code>{arg}</code>}
                  <span className={r && !r.ok ? "took bad" : "took"}>{r ? (r.ok ? `${r.ms}ms` : "failed") : "running"}</span></summary>
                {r && <Output raw={r.output} />}
              </details>
            </li>);
        }
        const Icon = MARK[s.kind];
        return (
          <li key={s.seq} className={s.kind}>
            <span className="pin">{Icon && <Icon size={15} aria-hidden />}</span>
            <div>{s.kind === "thought" ? <Thought text={p.text} typed={!!live && s.seq === newest} />
              : <p>{s.kind === "rejected" ? `Report sent back: ${p.problems.join("; ")}` : p.text}</p>}
              <time>{clock(s.ts)}</time></div>
          </li>);
      })}
      {live && <li className="working"><span className="pin" /><div><p role="status">Investigating</p></div></li>}
    </ol>
  );
}
