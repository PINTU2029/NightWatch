"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { CreditCard, Database, HardDrive, MemoryStick, Rocket, RotateCcw, Volume2, VolumeX } from "lucide-react";
import Link from "next/link";
import Charts from "@/components/Charts";
import Diagnosis from "@/components/Diagnosis";
import ServiceMap from "@/components/ServiceMap";
import Stages from "@/components/Stages";
import Timeline, { Thought } from "@/components/Timeline";
import { between, clock, ms, STATUS } from "@/lib/format";
import type { Incident, Step } from "@/lib/types";
import { useLive } from "@/lib/useLive";

type Fault = { key: string; title: string; button: string | null };
const FAULT: Record<string, [typeof Database, string]> = {
  db_index: [Database, "Drops an index on a million rows"], memory_leak: [MemoryStick, "The cache never forgets"],
  bad_deploy: [Rocket, "Crashes on an unknown coupon"], payments_outage: [CreditCard, "The provider answers 503"], disk_backup: [HardDrive, "A backup job runs wild"],
};

function Log({ rows }: { rows: Incident[] }) {
  return <ul className="log">{rows.map((i) => (
    <li key={i.id}><Link href={`/incidents/${i.id}`}><span className={`dot ${i.status}`} /><b>{i.report?.headline ?? i.title}</b>
      <span>{i.status === "resolved" ? `resolved in ${between(i.opened_at, i.resolved_at)}` : STATUS[i.status]}</span></Link></li>))}</ul>;
}

export default function Live() {
  const [voice, setVoice] = useState(false);
  const voiceRef = useRef(false);
  const say = useCallback((s: Step) => {
    if (!voiceRef.current || !["thought", "report", "recovered"].includes(s.kind) || !("speechSynthesis" in window)) return;
    if (s.kind !== "thought") speechSynthesis.cancel(); // the conclusion matters more than a backlog of thoughts
    const u = new SpeechSynthesisUtterance(s.payload.text);
    u.rate = 1.1;
    u.lang = "en-IN";
    speechSynthesis.speak(u);
  }, []);
  const { info, incident, steps, deploys, series, tick, connected } = useLive(say);
  const [faults, setFaults] = useState<Fault[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [now, setNow] = useState(0);
  const [past, setPast] = useState<Incident[]>([]);

  useEffect(() => {
    setNow(Date.now() / 1000);
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    const get = () => fetch("/api/chaos").then((r) => (r.ok ? r.json() : Promise.reject())).then(setFaults).catch(() => setTimeout(get, 3000));
    get();
  }, []);

  useEffect(() => { fetch("/api/incidents?limit=5").then((r) => (r.ok ? r.json() : [])).then(setPast).catch(() => {}); }, [incident?.status]);

  const open = incident && !["resolved", "closed"].includes(incident.status) ? incident : null;
  const recovered = incident?.status === "resolved" && now - +new Date(incident.resolved_at!) / 1000 < 90;
  const mood = !connected || tick?.reachable === false ? "down" : open ? open.status : recovered ? "resolved" : "ok";
  const canBreak = !open && !pending && !!tick?.ready && connected;
  useEffect(() => { document.title = open ? `Incident ${open.id} | NightWatch` : "NightWatch"; }, [open]);
  useEffect(() => { if (open) setPending(null); }, [open]);
  useEffect(() => { if (pending) { const t = setTimeout(() => setPending(null), 60000); return () => clearTimeout(t); } }, [pending]);

  async function post(path: string, key: string | null) {
    setMessage(""); setPending(key);
    const r = await fetch(path, { method: "POST" }).catch(() => null);
    if (!r?.ok) { setPending(null); setMessage((await r?.json().catch(() => null))?.detail ?? "NightWatch could not be reached."); }
    else if (!key) setMessage("The shop is back to its healthy version.");
  }

  // The form sits below the evidence on purpose, but the way to it has to be visible without scrolling.
  function reviewFix() {
    const form = document.querySelector<HTMLFormElement>(".approve");
    form?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    const name = form?.querySelector("input");
    (name?.value ? form?.querySelector<HTMLElement>(".primary") : name)?.focus({ preventScroll: true });
  }

  const s = tick?.signals ?? {};
  const head =
    mood === "down" ? (connected ? "The shop is not answering." : "Lost the connection to NightWatch. Trying again.") :
    open ? open.title : recovered ? (incident!.approved_by ? `Back to normal. Resolved in ${between(incident!.opened_at, incident!.resolved_at)}.` : "Back to normal, without NightWatch’s fix.") :
    pending ? "Something just broke. Waiting for NightWatch to notice." :
    tick?.ready ? "All quiet." : "Learning what normal looks like.";
  const sub =
    open ? { investigating: "NightWatch is investigating.", awaiting_approval: "Cause found. Nothing changes until you approve.", remediating: "Fix applied. Watching the signals recover.", needs_human: "NightWatch needs a human." }[open.status] :
    mood === "down" ? "" : recovered ? `Checkout answers in ${ms(s["latency_p50_ms|/checkout"] ?? 0)} again.` : tick?.ready ? "NightWatch is on patrol. Traffic moves at the shop’s real rate. Break something and follow the light." : "This takes about 40 seconds after a start.";
  const buttons = faults.filter((f) => f.button), more = faults.filter((f) => !f.button);

  const thought = open?.status === "investigating" ? steps.filter((x) => x.kind === "thought").at(-1) : undefined;
  const seen = open ?? (recovered ? incident : null);
  return (
    <main data-mood={pending && mood === "ok" ? "pending" : mood}>
      <section className="hero">
        <div className="say">
          <h1 className={open ? "long" : ""}>{head}</h1>
          {thought ? <div className="aloud"><Thought key={thought.seq} text={thought.payload.text} typed /></div> : <p>{sub}</p>}
          {open?.status === "awaiting_approval" && <button className="primary" onClick={reviewFix}>Review and approve the fix</button>}
          {seen && <Stages incident={seen} />}
          {open && <p className="timer"><b>{between(open.opened_at, new Date(now * 1000).toISOString())}</b> since the alert</p>}
        </div>
        <ServiceMap tick={tick} incident={open} steps={steps} deploys={deploys} mood={mood} />
      </section>

      <section className="chaos" aria-label="Break the shop">
        <div className="breakers">
          {buttons.map((f) => {
            const [Icon, note] = FAULT[f.key] ?? [Rocket, f.title];
            return <button key={f.key} className="breaker" disabled={!canBreak} aria-busy={pending === f.key} onClick={() => post(`/api/chaos/${f.key}`, f.key)}>
              <Icon size={22} aria-hidden /><b>{f.button}</b><span>{note}</span></button>;
          })}
        </div>
        <div className="tools">
          <select aria-label="More failures" value="" disabled={!canBreak} onChange={(e) => post(`/api/chaos/${e.target.value}`, e.target.value)}>
            <option value="" disabled>{more.length ? `${more.length} more ways to break it` : "More failures"}</option>
            {more.map((f) => <option key={f.key} value={f.key}>{f.title}</option>)}
          </select>
          <button className="quiet" onClick={() => post("/api/chaos/reset", null)}><RotateCcw size={16} aria-hidden />Restore the shop</button>
          <button className="quiet" aria-pressed={voice} onClick={() => { const on = !voice; setVoice(on); voiceRef.current = on; if (!on) window.speechSynthesis?.cancel(); }}>
            {voice ? <Volume2 size={16} aria-hidden /> : <VolumeX size={16} aria-hidden />}Read aloud</button>
          {message && <p role="status">{message}</p>}
        </div>
      </section>

      <div className="split">
        <section className="case">
          <div className="who"><h2>{incident ? `Investigation ${incident.id}` : "Logbook"}</h2><span>{incident?.engine ?? info?.engine}</span></div>
          {incident ? <>
            {incident.report && <Diagnosis incident={incident} steps={steps} deploys={deploys} needsPasscode={info?.needs_passcode} />}
            <Timeline steps={steps} live={incident.status === "investigating"} />
          </> : past.length ? <Log rows={past} /> : <p className="empty">No incidents yet. The first one you cause will be written up here.</p>}
        </section>
        <div>
          {now > 0 && <Charts series={series} deploys={deploys} incident={incident} from={now - 240} to={now} normal={tick?.normal} />}
          <section className="deploys">
            <h2>Recent deploys</h2>
            <ul>{deploys.slice(0, 5).map((d) => (
              <li key={d.id} className={incident?.report?.culprit_deploy_id === d.id ? "guilty" : ""}>
                <time>{clock(d.deployed_at)}</time><code>{d.version}</code><span>{d.message}</span><em>{d.author}</em>
              </li>))}</ul>
          </section>
          <details className="numbers"><summary>All signals as a table</summary>
            <table><tbody>{Object.entries(s).sort().map(([k, v]) => { const [n, r] = k.split("|"); return <tr key={k}><td>{n.replaceAll("_", " ")}</td><td>{r}</td><td>{v}</td></tr>; })}</tbody></table>
          </details>
        </div>
      </div>
    </main>
  );
}
