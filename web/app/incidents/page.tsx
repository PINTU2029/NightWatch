"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { between, day, STATUS } from "@/lib/format";
import type { Incident } from "@/lib/types";

export default function Incidents() {
  const [rows, setRows] = useState<Incident[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => { fetch("/api/incidents").then((r) => (r.ok ? r.json() : Promise.reject())).then(setRows).catch(() => setError(true)); }, []);
  return (
    <main className="page">
      <h1>Incidents</h1>
      {error && <p>NightWatch could not be reached. Check that the API is running, then reload.</p>}
      {rows?.length === 0 && <p>No incidents yet. Break something on the live page and it will be recorded here.</p>}
      {!!rows?.length && (
        <div className="scroll"><table className="list">
          <thead><tr><th>Incident</th><th>Cause</th><th>Status</th><th>Diagnosed in</th><th>Resolved in</th><th>Opened</th></tr></thead>
          <tbody>{rows.map((i) => (
            <tr key={i.id}>
              <td><Link href={`/incidents/${i.id}`}>{i.id}. {i.title}</Link></td><td>{i.report?.headline ?? "–"}</td>
              <td><span className={`dot ${i.status}`} />{STATUS[i.status]}</td><td>{between(i.opened_at, i.diagnosed_at)}</td><td>{between(i.opened_at, i.resolved_at)}</td><td>{day(i.opened_at)}</td>
            </tr>))}</tbody>
        </table></div>)}
    </main>
  );
}
