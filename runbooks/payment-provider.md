# Payment provider failing

Symptoms: checkout errors or slow checkout while other routes are fine.

First decide whose fault it is. If a recent deploy changed the timeout, path or credentials, it is ours: roll back. If nothing changed on our side and the provider returns 5xx or is slow, it is theirs: fail over to the backup provider.
