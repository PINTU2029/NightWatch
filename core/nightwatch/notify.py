"""Slack messages through an incoming webhook. Does nothing when no webhook is set."""
import logging

import httpx

from . import config as C

log = logging.getLogger("nightwatch.notify")


def blocks(inc: dict) -> dict:
    r = inc["report"]
    link = f"{C.DASHBOARD_URL}/incidents/{inc['id']}"
    ev = "\n".join(f"• {e['claim']}" for e in r["evidence"][:3])
    return {"text": f"Incident {inc['id']}: {r['headline']}", "blocks": [
        {"type": "header", "text": {"type": "plain_text", "text": f"Incident {inc['id']}: {inc['title']}"[:150]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{r['headline']}*\n{r['root_cause']}\n\n{ev}"[:2900]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*Suggested action:* `{r['action']['type']}` ({r['confidence']:.0%} confident)\n{r['action_reason']}"}},
        {"type": "actions", "elements": [{"type": "button", "style": "primary", "url": link,
                                          "text": {"type": "plain_text", "text": "Review and approve"}}]}]}


async def slack(payload: dict) -> bool:
    if not C.SLACK_WEBHOOK_URL:
        return False
    try:
        async with httpx.AsyncClient(timeout=5) as http:
            (await http.post(C.SLACK_WEBHOOK_URL, json=payload)).raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.warning("Slack message failed: %s", type(e).__name__)
        return False
