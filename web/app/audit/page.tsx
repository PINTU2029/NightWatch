"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { day } from "@/lib/format";

type Entry = { seq: number; ts: string; actor: string; action: string; incident_id: number | null; detail: string; hash: string };
export default function Audit() {
  const [d, setD] = useState<{ check: { intact: boolean; entries: number; broken_at?: number }; entries: Entry[] } | null>(null);
  useEffect(() => { fetch("/api/audit").then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => {}); }, []);
  return (
    <main className="page">
      <h1>Audit log</h1>
      <p className="lede">Every deploy, proposal, approval and action. Each entry includes the hash of the one before it, so changing an old entry breaks the chain.</p>
      {d && <p><span className={`dot ${d.check.intact ? "resolved" : "needs_human"}`} />{d.check.intact ? `Chain verified across ${d.check.entries} entries.` : `The chain is broken at entry ${d.check.broken_at}. Someone changed the log.`}</p>}
      <ol className="chain" style={{ marginTop: 26 }}>{d?.entries.map((e) => (
        <li key={e.seq}><time>{day(e.ts)}</time>
          <div><b>{e.actor}</b> {e.action.replaceAll("_", " ")}{e.incident_id && <> on <Link href={`/incidents/${e.incident_id}`}>incident {e.incident_id}</Link></>}<span>{e.detail}</span></div>
          <code title={e.hash}>{e.hash.slice(0, 12)}</code></li>))}</ol>
    </main>
  );
}
