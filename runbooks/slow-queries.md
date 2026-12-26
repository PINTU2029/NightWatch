# Database queries suddenly slow

Symptoms: p95 latency jumps on one route while other routes stay normal. Database query time rises, error rate stays low.

Check first: did a recent migration drop or change an index? Run explain_query on the slow route's query. A sequential scan on a large table means a missing index, or a condition that cannot use one: a cast on the column, a function around it, or a leading wildcard.

If the plan is fine, count queries per request. A jump means an N+1 pattern.

Fix: roll back the deploy that changed the query or the index.
