export const ms = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : v >= 10 ? `${Math.round(v)}ms` : `${v.toFixed(1)}ms`);
export const pct = (v: number) => `${Math.round(v * 100)}%`;
export const clock = (t: string | number) => new Date(typeof t === "number" ? t * 1000 : t).toLocaleTimeString([], { hour12: false });
export const day = (t: string) => new Date(t).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
export const between = (a: string, b: string | null) => {
  if (!b) return "–";
  const s = Math.max(0, Math.round((+new Date(b) - +new Date(a)) / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
};
export const STATUS: Record<string, string> = {
  investigating: "Investigating", awaiting_approval: "Waiting for you", remediating: "Recovering",
  needs_human: "Needs a human", resolved: "Resolved", closed: "Closed",
};
export function actionLabel(a: { type: string; params: Record<string, string | number> }, version?: string) {
  switch (a.type) {
    case "rollback_deploy": return `Roll back ${version ?? a.params.deploy_id}`;
    case "failover_payments": return "Switch to the backup payment provider";
    case "purge_backups": return "Stop the backup job and free the disk";
    case "terminate_db_session": return `End database session ${a.params.pid}`;
    case "block_client": return `Rate limit ${a.params.client_id}`;
    case "restart_service": return "Restart the shop";
    default: return "Hand over to a human";
  }
}
