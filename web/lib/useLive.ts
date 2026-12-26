"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Deploy, Incident, Series, Step, Tick } from "./types";

const KEEP_S = 300;
type State = { engine: string; provider: string; needs_passcode: boolean; slack: boolean };

export function useLive(onStep?: (s: Step) => void) {
  const [info, setInfo] = useState<State | null>(null);
  const [incident, setIncident] = useState<Incident | null>(null);
  const [steps, setSteps] = useState<Step[]>([]);
  const [deploys, setDeploys] = useState<Deploy[]>([]);
  const [series, setSeries] = useState<Series>({});
  const [tick, setTick] = useState<Tick | null>(null);
  const [connected, setConnected] = useState(true);
  // Which incident the steps belong to. Ids restart at 1 when the database is wiped, so the opening time is the key.
  const shown = useRef<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, m] = await Promise.all([fetch("/api/state"), fetch("/api/metrics?minutes=5")]);
      if (!s.ok || !m.ok) throw new Error();
      const st = await s.json();
      setInfo(st); setDeploys(st.deploys); setSeries(await m.json());
      if (st.tick?.ts) setTick(st.tick);
      if (st.incident) { shown.current = st.incident.opened_at; setIncident(st.incident); setSteps(st.steps); }
      setConnected(true);
    } catch { setConnected(false); }
  }, []);

  useEffect(() => {
    load();
    const es = new EventSource("/api/stream");
    let dropped = false;
    es.onopen = () => { if (dropped) load(); dropped = false; setConnected(true); };
    es.onerror = () => { dropped = true; setConnected(false); };
    es.addEventListener("tick", (e) => {
      const t: Tick = JSON.parse((e as MessageEvent).data);
      setTick(t);
      setSeries((old) => {
        const next: Series = { ...old };
        for (const [k, v] of Object.entries(t.signals)) next[k] = [...(old[k] ?? []).filter(([ts]) => ts > t.ts - KEEP_S), [t.ts, v]];
        return next;
      });
    });
    es.addEventListener("incident", (e) => {
      const i: Incident = JSON.parse((e as MessageEvent).data);
      if (shown.current !== i.opened_at) { shown.current = i.opened_at; setSteps([]); }
      setIncident(i);
    });
    es.addEventListener("step", (e) => {
      const s: Step = JSON.parse((e as MessageEvent).data);
      setSteps((old) => {
        const same = old.filter((x) => !x.incident_id || x.incident_id === s.incident_id);
        return same.some((x) => x.seq === s.seq) ? same : [...same, s].sort((a, b) => a.seq - b.seq);
      });
      onStep?.(s);
    });
    es.addEventListener("deploy", (e) => setDeploys((old) => [JSON.parse((e as MessageEvent).data), ...old].slice(0, 12)));
    return () => es.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);

  return { info, incident, steps, deploys, series, tick, connected };
}
