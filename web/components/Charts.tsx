"use client";
import Chart from "./Chart";
import type { Deploy, Incident, Series } from "@/lib/types";
import { ms, pct } from "@/lib/format";

// name, colour for chart lines (validated on the panel colour), brighter step for the map's moving dots
export const ROUTES: [string, string, string][] = [
  ["/orders", "#338ced", "#7ab8ff"], ["/checkout", "#e76624", "#ff9a63"], ["/products/{id}", "#00a888", "#4fe0c0"], ["/search", "#d28e05", "#ffc94d"]];
const ONE = "#338ced";

export default function Charts({ series, deploys, incident, from, to, normal = {} }: { series: Series; deploys: Deploy[]; incident: Incident | null; from: number; to: number; normal?: Record<string, number> }) {
  const by = (s: string) => ROUTES.map(([r, color]) => ({ name: r, color, points: series[`${s}|${r}`] ?? [] }));
  const one = (s: string, name: string) => [{ name, color: ONE, points: series[`${s}|`] ?? [] }];
  const open = incident && incident.status !== "resolved" && incident.status !== "closed";
  const hot = (s: string) => !!open && incident.alerts.some((a) => a.signal === s);
  const base = {
    from, to, marks: deploys.map((d) => ({ ts: +new Date(d.deployed_at) / 1000, label: `${d.version} ${d.message}` })),
    incidentFrom: open ? +new Date(incident.opened_at) / 1000 : undefined,
  };
  return (
    <section aria-label="Live signals">
      <div className="legend">
        {ROUTES.map(([r, c]) => <span key={r}><i style={{ background: c }} />{r}</span>)}
        <span><i className="deploymark" />deploy</span>
      </div>
      <div className="charts">
        <Chart {...base} title="Response time, slowest 5%" lines={by("latency_p95_ms")} format={ms} min={100} alarm={hot("latency_p95_ms")} />
        <Chart {...base} title="Failed requests" lines={by("error_rate")} format={pct} max={1} alarm={hot("error_rate")} />
        <Chart {...base} title="Memory" normal={normal["memory_mb|"]} lines={one("memory_mb", "Memory")} format={(v) => `${Math.round(v)} MB`} max={450} limit={{ value: 420, label: "Limit 420 MB" }} alarm={hot("memory_mb")} />
        <Chart {...base} title="Disk used" normal={normal["disk_used_pct|"]} lines={one("disk_used_pct", "Disk")} format={(v) => `${Math.round(v)}%`} max={100} alarm={hot("disk_used_pct")} />
        <Chart {...base} title="Requests per second" normal={normal["requests_per_s|"]} lines={one("requests_per_s", "Traffic")} format={(v) => `${Math.round(v)}`} min={50} alarm={hot("requests_per_s")} />
        <Chart {...base} title="Payment provider, slowest 5%" normal={normal["payments_p95_ms|"]} lines={one("payments_p95_ms", "Payments")} format={ms} min={100} />
      </div>
    </section>
  );
}
