# Verification record

Executed on 2026-11-27 with Python 3.12.14 and the repository's `uv.lock`.
All application schema changes and arrival fixtures used isolated local Docker
databases. Credentials are now configured in the untracked `.env`. Hosted API
access has been verified; direct PostgreSQL connectivity is blocked as described
below.

## Local results

- 17 unit/PostgreSQL integration tests passed; the opt-in end-to-end test passed
  separately. The only test warning is a dependency's TestClient deprecation notice.
- Ruff checks, formatting checks, `uv lock --check`, and `git diff --check` passed.
- Both final backend and worker Docker images built with `uv sync --frozen`.
- The training artifact accounted for 24,582 source transactions and 24,429 unique
  records, with 28 feature columns. All 1,890 merchant-day labels were ingested.
- Artifact checksum:
  `8b0fb678f4ac4f1215ff8cff040cc85016254340730b849d82e5cd091f8960dd`.
- Backfill/live overlap, missing-label arrivals, frozen unknown-category handling,
  actual PostgreSQL Feast online/historical parity, registry persistence, duplicate
  replay, and publication-failure recovery were exercised.
- Five live commit-to-Feast measurements were 1.024, 1.021, 1.019, 1.018, and 1.229
  seconds in the final end-to-end run. These are local development measurements,
  not a hosted Supabase performance guarantee.
- A hard-killed worker resumed and processed the arrival made during downtime.
  A separate consumer group replayed the retained source records without changing
  canonical feature counts.
- The final container smoke check returned 401 without API credentials, returned
  the 28-field schema with credentials, reported connector/task RUNNING, zero
  consumer lag, caught-up source counts, and zero pending publications.

End-to-end tests add clearly identified `live` fixtures derived from official rows
to the isolated database. They do not alter the supplied CSVs or add test labels.
Consequently, total local source counts grow when repeating that test, while the
fitted training artifact remains unchanged.

## Hosted Supabase checks

Read-only checks on 2026-11-27 established:

- Supabase API authentication works. HEAD requests returned HTTP 206 with exact
  source counts of **24,582 training transactions** and **1,890 daily labels**.
  These checks returned headers without transaction or card data.
- The configured direct PostgreSQL hostname resolves only to `AF_INET6` addresses.
- A direct TCP connection to port 5432 fails with `ENETUNREACH` (Linux errno 101)
  from this machine. The connection fails before PostgreSQL authentication.
- Consequently, the database password, PostgreSQL version, logical replication
  permissions, and hosted Feast/CDC execution remain unverified.
- No hosted setup, publication, or replication-slot changes were applied during
  these checks. Hosted ingestion has not started. Successful API access does not
  establish that Debezium is connected.

Credentials are excluded from this record and from Git.

## Remaining deployment checks

Restore direct database reachability using an IPv6-capable host/network or the
project's [paid IPv4 add-on](https://supabase.com/docs/guides/platform/ipv4-address).
Then rerun `preflight` with the configured `.env` and follow README setup
instructions after it succeeds. Verify project-specific replication permissions,
container connectivity, WAL retention, and live latency against that instance.
Pooler connections cannot be used for Debezium logical replication; see the
[Supabase FAQ](https://supabase.com/docs/guides/database/replication/manual-replication-faq).
The development deployment has one Kafka broker and an append-only source contract.
