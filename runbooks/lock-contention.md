# Requests stuck behind a lock

Symptoms: one route hangs until its statement timeout, then errors. The connection pool may fill up as a side effect.

inspect_database lists blocking sessions. A session that is idle in transaction holds its locks until it ends.

Fix: terminate the blocking session, then fix the job that opened it.
