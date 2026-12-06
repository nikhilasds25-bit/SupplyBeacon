# SupplyBeacon Render deployment

This is deployment guidance only; it does not create or change a Render
service. Do not enable a deploy, autoscaling, or billing change as part of this
code update.

## Service and disk settings

- Create one **Web Service** using the repository's root `Dockerfile`.
- Keep the Dockerfile `CMD` (`python deploy/start.py`); do not override it.
  `deploy/start.py` starts Uvicorn with one worker. The FastAPI lifespan starts
  one IMD polling thread in the same service and signals/joins it on shutdown.
- Attach one Render persistent disk with mount path **`/var/data`** before the
  first deploy. Startup checks that this is a mounted disk and refuses to
  start when it is missing or when configured state paths are outside it.
- Use exactly **one instance** and disable autoscaling. SQLite and the mounted
  disk are single-instance storage; the ingestion lease prevents overlapping
  polls, but it does not make SQLite a multi-instance database.
- Configure the service health check as `/health`. Render supplies `PORT`;
  do not set it manually.

## Environment

Set these in the Render service's environment configuration:

| Variable | Value |
| --- | --- |
| `SUPPLYBEACON_MASTER_WRITE_ENABLED` | `false` |
| `SUPPLYBEACON_LLM_ENABLED` | `false` |
| `SUPPLYBEACON_ALLOWED_ORIGINS` | `https://supply-beacon.vercel.app` |
| `LANGSMITH_TRACING` | `false` |
| `LANGCHAIN_TRACING_V2` | `false` |
| `SUPPLYBEACON_CURRENT_DATA_DIR` | `/var/data/current` |
| `SUPPLYBEACON_MASTER_DB_PATH` | `/var/data/master/supplybeacon_master.db` |
| `SUPPLYBEACON_MASTER_GENERATED_DIR` | `/var/data/master/generated` |
| `SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH` | `/var/data/imd_cap_archive.sqlite3` |
| `SUPPLYBEACON_IMD_CAP_BACKUP_DIR` | `/var/data/backups` |
| `SUPPLYBEACON_IMD_POLL_INTERVAL_SECONDS` | `900` (15 minutes; allowed range 60–86400) |
| `SUPPLYBEACON_IMD_CAP_BACKUP_KEEP` | `7` |

Render provides `RENDER=true`; do not set it yourself. The adapter uses the
existing default official CAP RSS URL unless
`SUPPLYBEACON_IMD_CAP_FEED_URL` is intentionally set to an approved HTTPS
IMD/CAP host. No provider credential is required. The archive and its backups
must remain on the same configured persistent disk; the application does not
silently redirect production writes to the image filesystem.

The worker polls immediately after API startup, then follows the configured
interval. It retries only transient errors with bounded backoff and does not
retry HTTP access denials. `GET /regional/india` remains read-only. Graceful
shutdown signals the worker and waits for an in-progress bounded fetch/archive
operation to finish. On an unclean process kill, the SQLite lease expires
within five minutes; a restarted service rechecks a held lease every 30
seconds instead of waiting a full polling interval before resuming.

## Backup and recovery

Primary archive evidence is retained indefinitely. To create a consistent
SQLite snapshot, run this from the service's Render Shell:

```text
python -m src.regional_intelligence.imd_ingestion --backup
```

The command writes to `/var/data/backups`, verifies `PRAGMA integrity_check`,
then retains the newest seven successful snapshots. If a custom directory is
configured, it must still be inside `/var/data`. Same-disk snapshots do not
protect against disk loss; enable Render/provider disk backups independently
when available.

For recovery, stop the Web Service, select a reviewed snapshot, and copy it to
a new file such as `/var/data/imd_cap_archive_restored.sqlite3`. Verify that
file with SQLite `PRAGMA integrity_check`, then set
`SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH` to that file and restart the service. This
preserves the prior archive and keeps a single active archive path. Do not
point the active archive into the rotating backup set.

No Render service, disk, environment variable, plan, billing setting, or
deployment is changed automatically by these instructions.
