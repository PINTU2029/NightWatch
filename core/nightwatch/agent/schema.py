"""What the agent must hand in. Pydantic checks the shape, `ground` checks it against what the agent actually saw."""
from typing import Literal, get_args

from pydantic import BaseModel, Field, field_validator

Category = Literal[
    "missing_index", "inefficient_query", "memory_leak", "code_bug", "bad_config", "connection_leak", "blocking_code",
    "schema_mismatch", "disk_exhaustion", "dependency_failure", "lock_contention", "traffic_surge", "unknown"]
ActionType = Literal["rollback_deploy", "failover_payments", "purge_backups", "terminate_db_session",
                     "block_client", "restart_service", "escalate_to_human"]
REQUIRED_PARAM = {"rollback_deploy": "deploy_id", "terminate_db_session": "pid", "block_client": "client_id"}


class Evidence(BaseModel):
    claim: str = Field(max_length=400)
    source: str = Field(description="Id of the tool call that shows this, for example T3")


class RuledOut(BaseModel):
    hypothesis: str
    why: str


class Action(BaseModel):
    type: ActionType
    params: dict[str, str | int] = {}

    @field_validator("params", mode="before")
    @classmethod
    def drop_blanks(cls, v):
        return {k: x for k, x in v.items() if x not in (None, "")} if isinstance(v, dict) else v or {}


class Report(BaseModel):
    headline: str = Field(max_length=200, description="One plain sentence: what broke and why")
    root_cause: str = Field(description="Two to four sentences explaining the mechanism")
    category: Category
    culprit_deploy_id: str | None = Field(None, description="Deploy that caused it, or null if no deploy did")
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence] = Field(min_length=2)
    ruled_out: list[RuledOut] = []
    action: Action
    action_reason: str
    follow_ups: list[str] = []

    @field_validator("culprit_deploy_id", mode="before")
    @classmethod
    def blank_is_none(cls, v):
        return None if v in ("", "null", "none", "None") else v


def tool_schema() -> dict:
    """The report as a plain JSON schema. Generated schemas use $ref, anyOf and defaults, which some model APIs reject,
    so this one is flat and spelled out. A test keeps it in step with the Pydantic model above."""
    def obj(required, **props):
        return {"type": "object", "properties": props, "required": required}

    def arr(items, note):
        return {"type": "array", "items": items, "description": note}
    s = {"type": "string"}
    return obj(
        ["headline", "root_cause", "category", "confidence", "evidence", "action", "action_reason"],
        headline={**s, "description": "One plain sentence, at most 200 characters: what broke and why"},
        root_cause={**s, "description": "Two to four sentences explaining the mechanism"},
        category={**s, "enum": list(get_args(Category))},
        culprit_deploy_id={**s, "description": "Id of the deploy that caused it. Required with rollback_deploy, and the same id. Leave it out only if no deploy is at fault"},
        confidence={"type": "number", "description": "From 0 to 1. Above 0.95 only if a tool result shows the mechanism directly, such as a query plan or a traceback"},
        evidence=arr(obj(["claim", "source"], claim={**s, "description": "At most 400 characters"},
                         source={**s, "description": "Id of the tool call that shows this, for example T3"}), "At least two items"),
        ruled_out=arr(obj(["hypothesis", "why"], hypothesis=s, why=s), "Suspects you cleared, and why"),
        action=obj(["type"], type={**s, "enum": list(get_args(ActionType))}, params=obj(
            [], deploy_id={**s, "description": "For rollback_deploy"}, pid={**s, "description": "For terminate_db_session"},
            client_id={**s, "description": "For block_client"})),
        action_reason=s,
        follow_ups=arr(s, "Ways to stop this happening again"))


def ground(report: Report, transcript: dict[str, str]) -> list[str]:
    """`transcript` maps tool-call id to the raw output. Returns the reasons to reject, empty when grounded."""
    problems = [f"evidence cites {e.source}, which is not a tool call you made" for e in report.evidence if e.source not in transcript]
    seen = "\n".join(transcript.values())
    if report.culprit_deploy_id and report.culprit_deploy_id not in seen:
        problems.append(f"culprit_deploy_id {report.culprit_deploy_id} never appeared in any tool result")
    need = REQUIRED_PARAM.get(report.action.type)
    if need:
        value = str(report.action.params.get(need, ""))
        if not value:
            problems.append(f"action {report.action.type} needs params.{need}")
        elif value not in seen:
            problems.append(f"action param {need}={value} never appeared in any tool result")
    if report.action.type == "rollback_deploy" and report.culprit_deploy_id != report.action.params.get("deploy_id"):
        problems.append("a rollback must target culprit_deploy_id")
    return problems
