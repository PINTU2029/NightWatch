# Memory keeps growing

Symptoms: memory climbs in a straight line and does not fall when traffic is flat. The worker is recycled at its limit and the climb starts again.

Check recent changes to caches, global lists and event listeners. A cache needs a size limit and keys that repeat. A request id or timestamp in a key means it never hits.

Fix: roll back. A restart only buys time.
