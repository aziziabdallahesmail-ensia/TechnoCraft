# Transaction streaming simulation

Run from the repository root with Python 3.12 and Docker Compose:

```bash
python backend/scripts/simulate_stream.py
```

The launcher builds a separate PostgreSQL, Kafka, Debezium, feature worker, model
runner, API, and frontend. Open the printed localhost URL, copy the access token
from the private file indicated in the terminal, and click **Start**. The normal
application can stay running.

Transactions retain their original dates and fields. Each insert commits into a
temporary database as `source_split='live'`, allowing the real CDC pipeline to
process it. Default random intervals are 0.01–0.05 seconds, seeded with 42. At
each historical day boundary, insertion waits for CDC and Feast publication,
then runs the existing merchant-day detector. Predictions appear after scoring;
there is no real-day wait. Training data and labels form a fixed reference.

The console refreshes every two seconds. Processing, duplicate and quarantine
states are distinct from model eligibility and merchant-day predictions. All
displayed simulation results come from its database. Saved offline insights,
forecasts, email delivery, and the assistant are disabled.

**Pause** takes effect before the next insert. A running scoring operation finishes
before pausing. **Stop replay** cancels further replay and inference, retaining
committed data and completed results; it does not score a partial day. **Resume**
continues a paused run. A stopped run cannot restart; launch a new session.

After completion, inspect the results for as long as needed. **End session** or
Ctrl+C in the launcher removes the session's containers, network, database/Kafka
volumes, and temporary credentials. Closing the browser does not end the session.
The main database and repository CSV/prediction files are never modified.

```bash
# Slower two-day demonstration
python backend/scripts/simulate_stream.py --days 2 --min-delay 0.25 --max-delay 0.75

# Automated two-day smoke run with cleanup
python backend/scripts/simulate_stream.py --days 2 --auto-start --auto-close

# Recovery after SIGKILL, host shutdown, or an interrupted cleanup
python backend/scripts/simulate_stream.py --cleanup sim_012345abcdef
```

Other options: `--input`, `--seed`, `--port`, `--startup-timeout` (300 seconds),
`--initial-timeout` (600), `--barrier-timeout` (300), and `--model-timeout` (900).
`--days N` includes the first N complete calendar days present in the selected
range, including intervening empty days. The script validates ordering and input
checksums. Runtime increases with model training; insertion delays alone are not
an estimate of total duration.

Runtime metadata and recovery manifests live under ignored
`.runtime/simulations/<run-id>/`, with private permissions. Cleanup targets only
the manifest's Compose project and verifies removal. If cleanup fails, keep that
directory and use the printed recovery command. Shared Docker build caches and
base images remain available for future runs.
