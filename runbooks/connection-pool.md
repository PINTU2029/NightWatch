# Connection pool exhausted

Symptoms: errors that say no free connection, and every route fails at the same time.

The pool is almost never the root cause. Look for one of three: a code path that takes a connection and does not return it, queries that became slow, or sessions waiting on a lock held elsewhere. Check blocking sessions before reading code.

Fix: roll back a leak, terminate the blocking session for a lock. Making the pool bigger only delays the failure.
