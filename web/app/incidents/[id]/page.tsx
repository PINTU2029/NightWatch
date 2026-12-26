"use client";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import Charts from "@/components/Charts";
import Diagnosis from "@/components/Diagnosis";
import Stages from "@/components/Stages";
import Timeline from "@/components/Timeline";
import { between, day, STATUS } from "@/lib/format";
import type { Deploy, Incident, Series, Step } from "@/lib/types";

export default function IncidentPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<{ incident: Incident; steps: Step[] } | null>(null);
  const [series, setSeries] = useState<Series>({});
  const [deploys, setDeploys] = useState<Deploy[]>([]);
  const [info, setInfo] = useState<{ needs_passcode: boolean } | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      const r = await fetch(`/api/incidents/${id}`).catch(() => null);
      if (!r?.ok) return setMissing(true);
      const d = await r.json();
      setData(d);
      const end = new Date(+new Date(d.incident.resolved_at ?? Date.now()) + 20000);
      const minutes = Math.min(30, Math.ceil((+end - +new Date(d.incident.opened_at)) / 60000) + 1);
      const [m, s] = await Promise.all([fetch(`/api/metrics?minutes=${minutes}&end=${end.toISOString()}`), fetch("/api/state")]);
      if (m.ok) setSeries(await m.json());
      if (s.ok) { const st = await s.json(); setDeploys(st.deploys); setInfo(st); }
      if (!["resolved", "closed"].includes(d.incident.status)) timer = setTimeout(load, 3000);
    };
    load();
    return () => clearTimeout(timer);
  }, [id]);

  if (missing) return <main className="page"><h1>Incident not found</h1><p>It may have been removed, or the API is not running.</p></main>;
  if (!data) return <main className="page" />;
  const { incident: i, steps } = data;
  const all = Object.values(series).flatMap((p) => p.map((x) => x[0]));
  return (
    <main className="page wide">
      <h1>{i.title}</h1>
      <Stages incident={i} />
      <dl className="facts">
        <div><dt>Status</dt><dd><span className={`dot ${i.status}`} />{STATUS[i.status]}</dd></div>
        <div><dt>Opened</dt><dd>{day(i.opened_at)}</dd></div>
        <div><dt>Diagnosed in</dt><dd>{between(i.opened_at, i.diagnosed_at)}</dd></div>
        <div><dt>Resolved in</dt><dd>{between(i.opened_at, i.resolved_at)}</dd></div>
        <div><dt>Investigated by</dt><dd>{i.engine ?? "–"}{i.usage ? `, ${i.usage.tool_calls} tool calls` : ""}</dd></div>
        <div><dt>Postmortem</dt><dd><a href={`/api/incidents/${i.id}/postmortem`} download={`incident-${i.id}.md`}>Download</a></dd></div>
      </dl>
      <div className="split">
        <div>
          {all.length > 0 && <Charts series={series} deploys={deploys} incident={i} from={Math.min(...all)} to={Math.max(...all)} />}
          <h2>How it was investigated</h2>
          <Timeline steps={steps} live={i.status === "investigating"} />
        </div>
        <aside>{i.report && <Diagnosis incident={i} steps={steps} deploys={deploys} needsPasscode={info?.needs_passcode} />}</aside>
      </div>
    </main>
  );
}
