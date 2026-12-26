"use client";
import { CreditCard, Database, HardDrive, MemoryStick, Rocket, Users } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ms, pct } from "@/lib/format";
import type { Deploy, Incident, Step, Tick } from "@/lib/types";
import { ROUTES } from "./Charts";
import { Lantern } from "./Nav";
import { TOOL } from "./Timeline";

const SPILL = 200; // the light may reach past the map, so the canvas is larger than the map by this much on every side

type Id = "customers" | "release" | "/orders" | "/checkout" | "/products/{id}" | "/search" | "postgres" | "payments" | "memory" | "disk";
const AT: Record<Id, [number, number]> = {
  customers: [0.09, 0.56], release: [0.43, 0.1],
  "/orders": [0.43, 0.3], "/checkout": [0.43, 0.5], "/products/{id}": [0.43, 0.7], "/search": [0.43, 0.9],
  postgres: [0.85, 0.16], payments: [0.85, 0.4], disk: [0.85, 0.64], memory: [0.85, 0.88],
};
const USES: Record<string, Id[]> = {
  "/orders": ["postgres"], "/checkout": ["postgres", "payments", "disk"], "/products/{id}": ["postgres", "memory"], "/search": ["postgres"],
};
const PATROL: Id[] = ["postgres", "payments", "/checkout", "customers", "/orders", "release", "memory", "disk", "/search"];
const LOOKS_AT: Record<string, Id> = {
  service_overview: "/checkout", recent_deploys: "release", get_deploy_diff: "release", read_code: "release", explain_query: "postgres",
  inspect_database: "postgres", check_payments: "payments", disk_usage: "disk", traffic_by_client: "customers", query_logs: "/checkout", search_knowledge: "release",
};
const CAUSE_AT: Record<string, Id> = {
  missing_index: "postgres", inefficient_query: "postgres", lock_contention: "postgres", schema_mismatch: "postgres", connection_leak: "postgres",
  dependency_failure: "payments", memory_leak: "memory", disk_exhaustion: "disk", traffic_surge: "customers",
};
const ALERT_AT = (signal: string, route: string): Id =>
  route ? (route as Id) : signal === "memory_mb" ? "memory" : signal === "disk_used_pct" ? "disk" : "customers";

function lookingAt(incident: Incident | null, steps: Step[]): Id | null {
  if (!incident) return null;
  if (incident.report) {
    return CAUSE_AT[incident.report.category] ?? (incident.report.culprit_deploy_id ? "release" : null);
  }
  const call = steps.filter((s) => s.kind === "tool_call").at(-1)?.payload;
  if (call?.tool === "get_metric") {
    const { signal = "", route = "" } = call.args ?? {};
    if (route in USES) return route as Id;
    return signal.startsWith("db_") ? "postgres" : signal.startsWith("payments") ? "payments" : signal.startsWith("memory") ? "memory" : signal.startsWith("disk") ? "disk" : "/checkout";
  }
  if (call) return LOOKS_AT[call.tool] ?? "/checkout";
  return incident.alerts[0] ? ALERT_AT(incident.alerts[0].signal, incident.alerts[0].route) : null;
}

type Dot = { route: string; dep: Id; leg: 0 | 1; t: number; speed: number; fails: boolean; lane: number };

export default function ServiceMap({ tick, incident, steps, deploys, mood }: { tick: Tick | null; incident: Incident | null; steps: Step[]; deploys: Deploy[]; mood: string }) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const lamp = useRef<HTMLDivElement>(null);
  const live = useRef({ tick, target: null as Id | null, mood, patrol: "postgres" as Id });
  const [patrol, setPatrol] = useState<Id>("postgres");
  const s = tick?.signals ?? {}, n = tick?.normal ?? {};
  const target = lookingAt(incident, steps);
  live.current = { tick, target, mood, patrol };

  useEffect(() => {
    let i = 0;
    const t = setInterval(() => setPatrol(PATROL[(i = (i + 1) % PATROL.length)]), 3600);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const el = canvas.current!, wrap = box.current!, g = el.getContext("2d")!;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let w = 0, h = 0, raf = 0, last = performance.now();
    const dots: Dot[] = [], due: Record<string, number> = {};
    const light = { x: 0, y: 0, on: false };
    const size = () => {
      w = wrap.clientWidth; h = wrap.clientHeight;
      const d = Math.min(devicePixelRatio || 1, 1.5);
      el.width = (w + 2 * SPILL) * d; el.height = (h + 2 * SPILL) * d; g.setTransform(d, 0, 0, d, SPILL * d, SPILL * d);
    };
    const ro = new ResizeObserver(() => { size(); if (still) draw(0); });
    ro.observe(wrap);
    const xy = (id: Id) => [AT[id][0] * w, AT[id][1] * h] as const;
    const curve = (a: Id, b: Id, t: number) => {
      const [x0, y0] = xy(a), [x1, y1] = xy(b), mx = (x0 + x1) / 2, u = 1 - t;
      return [u * u * u * x0 + 3 * u * u * t * mx + 3 * u * t * t * mx + t * t * t * x1, (u * u * u + 3 * u * u * t) * y0 + (3 * u * t * t + t * t * t) * y1] as const;
    };
    const wire = (a: Id, b: Id) => {
      const [x0, y0] = xy(a), [x1, y1] = xy(b), mx = (x0 + x1) / 2;
      g.beginPath(); g.moveTo(x0, y0); g.bezierCurveTo(mx, y0, mx, y1, x1, y1); g.stroke();
    };

    function draw(dt: number) {
      const { tick, target, patrol } = live.current, sig = tick?.signals ?? {};
      g.clearRect(-SPILL, -SPILL, w + 2 * SPILL, h + 2 * SPILL);
      // the lantern
      const [tx, ty] = xy(target ?? patrol);
      if (!light.on || still) { light.x = tx; light.y = ty; light.on = true; }
      const k = 1 - Math.exp(-dt * (target ? 4 : 1.3));
      light.x += (tx - light.x) * k; light.y += (ty - light.y) * k;
      if (lamp.current) lamp.current.style.transform = `translate(${light.x}px, ${light.y}px)`;
      const r = target ? 195 : 150, glow = g.createRadialGradient(light.x, light.y, 0, light.x, light.y, r);
      glow.addColorStop(0, target ? "rgba(255,214,130,.62)" : "rgba(255,214,130,.34)");
      glow.addColorStop(0.45, target ? "rgba(255,190,90,.2)" : "rgba(255,190,90,.1)");
      glow.addColorStop(1, "rgba(255,190,90,0)");
      g.fillStyle = glow; g.fillRect(light.x - r, light.y - r, r * 2, r * 2);
      // wires
      g.lineWidth = 1.5; g.strokeStyle = "rgba(255,255,255,.17)";
      for (const [route] of ROUTES) { wire("customers", route as Id); for (const d of USES[route]) wire(route as Id, d); }
      if (still) return;
      // dots appear at each route's measured rate, in its colour, and move slower when the route is slower
      if (tick?.reachable) for (const [route] of ROUTES) {
        due[route] = (due[route] ?? 0) + dt * Math.min(sig[`requests_per_s|${route}`] ?? 0, 45);
        while (due[route] >= 1 && dots.length < 420) {
          due[route] -= 1;
          const deps = USES[route], slow = Math.log10(Math.max(sig[`latency_p95_ms|${route}`] ?? 5, 5) / 5);
          dots.push({ route, dep: deps[Math.floor(Math.random() * deps.length)], leg: 0, t: -Math.random() * 0.2, speed: 1 / (0.8 + slow * 1.5),
            fails: Math.random() < (sig[`error_rate|${route}`] ?? 0), lane: (Math.random() - 0.5) * 9 });
        }
        due[route] = Math.min(due[route], 2);
      }
      g.lineCap = "round";
      for (let i = dots.length - 1; i >= 0; i--) {
        const p = dots[i];
        p.t += dt * (p.leg ? p.speed : 1.15);
        if (p.t >= 1) { if (p.leg) { dots.splice(i, 1); continue; } p.leg = 1; p.t = 0; }
        if (p.t < 0) continue;
        const a: Id = p.leg ? (p.route as Id) : "customers", b: Id = p.leg ? p.dep : (p.route as Id);
        const bad = p.fails && p.leg === 1 && p.t > 0.4, fall = bad ? (p.t - 0.4) * 1.6 : 0;
        if (fall >= 0.9) { dots.splice(i, 1); continue; }
        const at = bad ? 0.4 : p.t, spread = Math.sin(at * Math.PI) * p.lane;
        const [x, y] = curve(a, b, at), [px, py] = curve(a, b, Math.max(at - 0.045, 0));
        g.globalAlpha = bad ? 1 - fall : 1;
        g.strokeStyle = g.fillStyle = bad ? "#ff8f98" : ROUTES.find(([r]) => r === p.route)![2];
        if (bad) { g.beginPath(); g.arc(x + fall * p.lane * 3, y + spread + fall * fall * 90, 3.2, 0, 7); g.fill(); }
        else { g.lineWidth = 3; g.beginPath(); g.moveTo(px, py + spread); g.lineTo(x, y + spread); g.stroke(); }
        g.globalAlpha = 1;
      }
    }
    // 30 frames a second is smooth enough here and leaves the CPU to the shop on small laptops.
    const loop = (now: number) => { if (now - last > 30) { draw(Math.min((now - last) / 1000, 0.1)); last = now; } raf = requestAnimationFrame(loop); };
    size();
    if (still) draw(0); else raf = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, []);

  const open = incident && !["resolved", "closed"].includes(incident.status);
  const hurt = new Set<Id>(open ? incident.alerts.map((a) => ALERT_AT(a.signal, a.route)) : []);
  if (open && (s["payments_error_rate|"] ?? 0) > 0.1) hurt.add("payments");
  if (open && n["db_query_p95_ms|"] && s["db_query_p95_ms|"] > Math.max(4 * n["db_query_p95_ms|"], 15)) hurt.add("postgres");
  const cause = open && incident.report ? target : null;
  const guilty = open && incident.report?.culprit_deploy_id;
  const now = deploys[0];
  const call = steps.filter((x) => x.kind === "tool_call").at(-1)?.payload.tool;
  const doing = !open ? null : incident.report ? (incident.status === "remediating" ? "Checking the fix" : target ? "This is the cause" : null) : call ? TOOL[call]?.[0] : "Something is wrong";
  const css = (id: Id, extra = "") => ({
    className: `node ${extra} ${hurt.has(id) ? "hurt" : ""} ${cause === id || (id === "release" && guilty) ? "cause" : ""} ${(target ?? patrol) === id ? "lit" : ""}`,
    style: { left: `${AT[id][0] * 100}%`, top: `${AT[id][1] * 100}%` },
  });
  const v = (key: string, f: (x: number) => string) => (s[key] === undefined ? "–" : f(s[key]));

  return (
    <div className="map" ref={box} role="group" aria-label="Live map of the shop. Moving dots show the measured traffic.">
      <canvas ref={canvas} aria-hidden style={{ left: -SPILL, top: -SPILL, width: `calc(100% + ${2 * SPILL}px)`, height: `calc(100% + ${2 * SPILL}px)` }} />
      <div {...css("customers", "round")}><Users size={20} aria-hidden /><b>{v("requests_per_s|", (x) => `${Math.round(x)}/s`)}</b><span>Customers</span></div>
      <div {...css("release", "wide")}><Rocket size={16} aria-hidden /><b>{now?.version ?? "–"}</b><span>{now?.message ?? "Shop"}</span></div>
      {ROUTES.map(([route, , bright]) => {
        const err = s[`error_rate|${route}`] ?? 0;
        return <div key={route} {...css(route as Id, "route")}><i style={{ background: bright }} /><span>{route.replace("/{id}", "")}</span>
          <b>{err > 0.02 ? `${pct(err)} fail` : v(`latency_p95_ms|${route}`, ms)}</b></div>;
      })}
      <div {...css("postgres")}><Database size={18} aria-hidden /><span>Postgres</span><b>{v("db_query_p95_ms|", ms)}</b></div>
      <div {...css("payments")}><CreditCard size={18} aria-hidden /><span>Payments</span><b>{(s["payments_error_rate|"] ?? 0) > 0.02 ? `${pct(s["payments_error_rate|"])} fail` : v("payments_p95_ms|", ms)}</b></div>
      <div {...css("disk")}><HardDrive size={18} aria-hidden /><span>Disk</span><b>{v("disk_used_pct|", (x) => `${Math.round(x)}%`)}</b><em style={{ width: `${Math.min(s["disk_used_pct|"] ?? 0, 100)}%` }} /></div>
      <div ref={lamp} className="lamp" aria-hidden><div><Lantern size={30} />{doing && <span>{doing}</span>}</div></div>
      <div {...css("memory")}><MemoryStick size={18} aria-hidden /><span>Memory</span><b>{v("memory_mb|", (x) => `${Math.round(x)} MB`)}</b><em style={{ width: `${Math.min((s["memory_mb|"] ?? 0) / 4.2, 100)}%` }} /></div>
    </div>
  );
}
