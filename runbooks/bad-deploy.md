# Errors right after a deploy

Symptoms: 5xx or rejected requests begin within a minute of a deploy.

Read the traceback and match the failing file to the diff. If a query fails because a column does not exist, a migration went out without its code change.

Fix: roll back the deploy that touched the failing line, even if other deploys came after it.
