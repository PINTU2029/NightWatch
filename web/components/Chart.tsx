"use client";
import { useEffect, useId, useRef, useState } from "react";
import { clock } from "@/lib/format";

export type Line = { name: string; color: string; points: [number, number][] };
type Props = {
  title: string; lines: Line[]; format: (v: number) => string; from: number; to: number; min?: number; max?: number;
  marks?: { ts: number; label: string }[]; incidentFrom?: number; limit?: { value: number; label: string }; alarm?: boolean; normal?: number;
};

const H = 128, PAD = { l: 54, r: 10, t: 8, b: 18 };

function nice(max: number) {
  const p = 10 ** Math.floor(Math.log10(max));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((v) => v >= max) ?? max;
}

export default function Chart({ title, lines, format, from, to, min = 1, max, marks = [], incidentFrom, limit, alarm, normal }: Props) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(320);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    if (box.current) ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const shown = lines.map((l) => ({ ...l, points: l.points.filter(([t]) => t >= from && t <= to) }));
  const top = max ?? nice(Math.max(min, ...shown.flatMap((l) => l.points.map((p) => p[1]))) * 1.05);
  const x = (t: number) => PAD.l + ((t - from) / (to - from)) * (w - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - Math.min(v, top) / top) * (H - PAD.t - PAD.b);
  const path = (pts: [number, number][]) =>
    pts.map(([t, v], i) => `${i && t - pts[i - 1][0] < 12 ? "L" : "M"}${x(t).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const near = (pts: [number, number][], t: number) =>
    pts.reduce<[number, number] | null>((a, p) => (!a || Math.abs(p[0] - t) < Math.abs(a[0] - t) ? p : a), null);
  const last = shown[0]?.points.at(-1);

  return (
    <figure className={`chart ${alarm ? "alarm" : ""}`}>
      <figcaption>
        <span>{title}</span>
        {lines.length === 1 && last && <strong>{format(last[1])}</strong>}
      </figcaption>
      <div ref={box} className="plot"
        onPointerMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const t = from + ((e.clientX - r.left - PAD.l) / (w - PAD.l - PAD.r)) * (to - from);
          setHover(t >= from && t <= to ? t : null);
        }}
        onPointerLeave={() => setHover(null)}>
        <svg width={w} height={H} role="img" aria-label={`${title}. ${shown.map((l) => `${l.name} ${l.points.length ? format(l.points.at(-1)![1]) : "no data"}`).join(", ")}`}>
          {incidentFrom && incidentFrom < to && (
            <rect x={x(Math.max(incidentFrom, from))} y={PAD.t} width={x(to) - x(Math.max(incidentFrom, from))} height={H - PAD.t - PAD.b} className="shade" />
          )}
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line x1={PAD.l} x2={w - PAD.r} y1={y(top * f)} y2={y(top * f)} className="grid" />
              <text x={PAD.l - 6} y={y(top * f) + 4} textAnchor="end">{f ? format(top * f) : "0"}</text>
            </g>
          ))}
          <text x={PAD.l} y={H - 3}>{clock(from)}</text>
          <text x={w - PAD.r} y={H - 3} textAnchor="end">{clock(to)}</text>
          {marks.filter((m) => m.ts > from && m.ts < to).map((m, i) => (
            <path key={i} d={`M${x(m.ts)},${PAD.t}V${H - PAD.b}`} className="mark"><title>{m.label}</title></path>
          ))}
          {limit && limit.value < top && (
            <g><line x1={PAD.l} x2={w - PAD.r} y1={y(limit.value)} y2={y(limit.value)} className="limit" />
              <text x={w - PAD.r} y={y(limit.value) - 4} textAnchor="end">{limit.label}</text></g>
          )}
          {normal !== undefined && normal > 0 && normal < top && <line x1={PAD.l} x2={w - PAD.r} y1={y(normal)} y2={y(normal)} className="normal"><title>{`Normal: ${format(normal)}`}</title></line>}
          {shown.length === 1 && shown[0].points.length > 1 && (() => {
            const p = shown[0].points, base = H - PAD.b;
            return <><defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={shown[0].color} stopOpacity=".38" /><stop offset="1" stopColor={shown[0].color} stopOpacity="0" /></linearGradient></defs>
              <path d={p.map(([t, v], i) => (i && t - p[i - 1][0] < 12 ? `L${x(t)},${y(v)}` : `${i ? `L${x(p[i - 1][0])},${base}Z` : ""}M${x(t)},${base}L${x(t)},${y(v)}`)).join("") + `L${x(p.at(-1)![0])},${base}Z`} fill={`url(#${id})`} /></>;
          })()}
          {shown.map((l) => <path key={l.name} d={path(l.points)} fill="none" stroke={l.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />)}
          {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={H - PAD.b} className="cross" />}
        </svg>
        {hover !== null && (
          <div className="tip" style={x(hover) > w / 2 ? { right: w - x(hover) + 10 } : { left: x(hover) + 10 }}>
            <div>{clock(hover)}</div>
            {shown.map((l) => { const p = near(l.points, hover); return p && <div key={l.name}><i style={{ background: l.color }} />{l.name} <b>{format(p[1])}</b></div>; })}
          </div>
        )}
      </div>
    </figure>
  );
}
