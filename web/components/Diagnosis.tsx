"use client";
import { useEffect, useState } from "react";
import { actionLabel, clock, pct } from "@/lib/format";
import type { Deploy, Incident, Step } from "@/lib/types";
import Diff from "./Diff";

function jump(id: string) {
  const el = document.getElementById(`step-${id}`);
  const d = el?.querySelector("details");
  if (d) d.open = true;
  el?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

export default function Diagnosis({ incident, steps = [], deploys = [], needsPasscode }: { incident: Incident; steps?: Step[]; deploys?: Deploy[]; needsPasscode?: boolean }) {
  const r = incident.report!;
  const [who, setWho] = useState("");
  const [pass, setPass] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { try { setWho(localStorage.getItem("nw-name") ?? ""); } catch { /* storage is optional */ } }, []);
  const at = deploys.findIndex((d) => d.id === r.culprit_deploy_id);
  const culprit = deploys[at];
  // The change itself says more than any summary, so show the diff the agent read.
  const diff = steps.filter((x) => x.kind === "tool_result" && x.payload.tool === "get_deploy_diff").map((x) => { try { return JSON.parse(x.payload.output); } catch { return null; } })
    .find((x) => x?.id === r.culprit_deploy_id)?.diff as string | undefined;
  const label = actionLabel(r.action, culprit?.version);
  // Rolling back to before the culprit also removes anything released after it, so the approver must know.
  const alsoUndone = r.action.type === "rollback_deploy" && at > 0
    ? deploys.slice(0, at).filter((d) => d.kind === "deploy" && d.author !== "release-bot") : [];

  async function decide(kind: "approve" | "reject") {
    setBusy(true); setError("");
    try { localStorage.setItem("nw-name", who); } catch { /* storage is optional */ }
    const res = await fetch(`/api/incidents/${incident.id}/${kind}`, {
      method: "POST", headers: { "content-type": "application/json", "x-approver-token": pass }, body: JSON.stringify({ who: who.trim() }),
    }).catch(() => null);
    if (!res?.ok) { const d = await res?.json().catch(() => null); setError(d?.detail ?? d?.error ?? "NightWatch could not be reached. Try again."); }
    setBusy(false);
  }

  return (
    <article className="diagnosis">
      <h2>{r.headline}</h2>
      <p>{r.root_cause}</p>
      {(culprit || diff) && <div className="exhibit">
        {culprit && <p><code>{culprit.version}</code> {culprit.message}<span>{culprit.author}, {clock(culprit.deployed_at)}</span></p>}
        {diff && <Diff text={diff} max={16} />}
      </div>}
      {r.evidence.length > 0 && <><h3>Evidence</h3>
        <ul className="evidence">{r.evidence.map((e, i) => <li key={i}><button className="tid" onClick={() => jump(e.source)} title="Show this step">{e.source}</button>{e.claim}</li>)}</ul></>}
      {r.ruled_out.length > 0 && <><h3>Ruled out</h3><ul className="ruled">{r.ruled_out.map((x, i) => <li key={i}><s>{x.hypothesis}</s> {x.why}</li>)}</ul></>}
      <p className="sure"><span className="bar" aria-hidden><i style={{ width: pct(r.confidence) }} /></span>{pct(r.confidence)} confident</p>

      {incident.status === "awaiting_approval" && (
        <form className="approve" onSubmit={(e) => { e.preventDefault(); decide("approve"); }}>
          <p>{r.action_reason}</p>
          {alsoUndone.length > 0 && <p className="warn">This also undoes {alsoUndone.length === 1 ? "a later deploy" : `${alsoUndone.length} later deploys`}: {alsoUndone.map((d) => `${d.version} (${d.message})`).join(", ")}.</p>}
          <div className="fields">
            <label>Your name<input value={who} onChange={(e) => setWho(e.target.value)} required maxLength={60} autoComplete="name" /></label>
            {needsPasscode && <label>Approver passcode<input type="password" value={pass} onChange={(e) => setPass(e.target.value)} required autoComplete="off" /></label>}
          </div>
          <div className="buttons">
            <button className="primary" disabled={busy}>{busy ? "Running" : label}</button>
            <button type="button" className="quiet" disabled={busy || !who.trim()} onClick={() => decide("reject")}>Reject</button>
          </div>
          {error && <p className="error" role="alert">{error}</p>}
        </form>
      )}
      {incident.action_result && <p className="result">{incident.action_result}. Approved by {incident.approved_by}.</p>}
      {incident.status === "needs_human" && !incident.action_result && <p className="result">NightWatch stopped here. The next step is yours. “Restore the shop” brings the demo back.</p>}
    </article>
  );
}
