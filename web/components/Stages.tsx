import { Check } from "lucide-react";
import { between } from "@/lib/format";
import type { Incident } from "@/lib/types";

/** The five moments of an incident, with how long after the alert each one came. */
export default function Stages({ incident: i }: { incident: Incident }) {
  const over = i.status === "resolved";
  const rows: [string, string | null, boolean][] = [
    ["Noticed", i.opened_at, true],
    ["Cause found", i.diagnosed_at, !!i.diagnosed_at],
    [i.status === "needs_human" && !i.approved_at ? "Rejected" : "Approved", i.approved_at, !!i.approved_at],
    ["Recovered", i.resolved_at, over],
  ];
  const next = rows.findIndex((r) => !r[2]);
  return (
    <ol className="stages">
      {rows.map(([label, at, done], n) => (
        <li key={label} className={done ? "done" : n === next && !over ? "next" : ""}>
          <i>{done && <Check size={13} strokeWidth={3.5} aria-hidden />}</i>
          <b>{label}</b><span>{done && at ? (n ? `+${between(i.opened_at, at)}` : new Date(at).toLocaleTimeString([], { hour12: false })) : over && !done ? "skipped" : ""}</span>
        </li>))}
    </ol>
  );
}
