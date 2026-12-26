export type Alert = { signal: string; route: string; value: number; baseline: number; message: string; severity: string };
export type Report = {
  headline: string; root_cause: string; category: string; culprit_deploy_id: string | null; confidence: number;
  evidence: { claim: string; source: string }[]; ruled_out: { hypothesis: string; why: string }[];
  action: { type: string; params: Record<string, string | number> }; action_reason: string; follow_ups: string[];
};
export type Incident = {
  id: number; title: string; status: string; severity: string; alerts: Alert[]; opened_at: string; diagnosed_at: string | null;
  approved_at: string | null; resolved_at: string | null; report: Report | null; engine: string | null;
  usage: { input_tokens: number; output_tokens: number; tool_calls: number; seconds: number } | null;
  approved_by: string | null; action_result: string | null;
};
export type Step = { incident_id?: number; seq: number; ts: string; kind: string; payload: any };
export type Deploy = { id: string; version: string; author: string; message: string; files: string[]; kind: string; deployed_at: string };
export type Series = Record<string, [number, number][]>;
export type Tick = { ts: number; reachable: boolean; healthy?: boolean; ready?: boolean; signals: Record<string, number>; normal?: Record<string, number> };
