# Disk filling up

Symptoms: disk use climbs quickly, then writes fail with No space left on device.

Find the directory that grows. Logs growing usually means a changed log level or retention, so check deploys. Backups growing means the backup job is not cleaning up, and no rollback will help: stop the job and purge its files.
