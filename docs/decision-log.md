# Decision Log

Recorded during implementation on 2026-11-27. These are implementation records;
their repository commit history supplies the submission audit timestamps.

| ID | Alternatives | Decision and evidence | Revisit when |
| --- | --- | --- | --- |
| 01 | Custom queue; PGMQ; Debezium/Kafka | Use Debezium/Kafka, explicitly selected by the user, to combine a source snapshot with continuous capture and replay. | The deployment no longer needs a retained event stream. |
| 02 | Separate CSV backfill; connector snapshot | Use Debezium's initial snapshot of database records, then resume from persisted source offsets. The hosted database is the normal source. | An upstream source no longer supports logical replication. |
| 03 | Float/base64 decimals; string decimals | Transport amounts as decimal strings and retain exact Decimal/numeric values through cleaning. Convert only the model-facing amount feature to float64. | The feature contract requires exact decimal serving. |
| 04 | Integer category codes; one-hot | Freeze one-hot vocabularies, with missing and unknown buckets, following the user's choice. The current schema has 22 indicators. | A new feature/model version deliberately changes encoding. |
| 05 | Drop missing amounts; zero fill; median | Impute missing amounts with a frozen median fitted on unique training rows, following the user's choice. Flag imputation and preserve raw source data. | Validation demonstrates a better documented policy. |
| 06 | Absolute values; clipping; preserve signed values | Preserve negative, zero, and large amounts. Flag negative values; large values may carry operational signals. | A verified business rule establishes invalid amount semantics. |
| 07 | UTC interpretation; Algerian local interpretation | Interpret naive timestamps in Africa/Algiers, explicitly selected by the user. Decode Debezium wall-clock epochs before localizing. | The source introduces an explicit timezone contract. |
| 08 | Merchant entity; transaction entity | Use canonical transaction IDs in Feast so one merchant's later transaction does not overwrite all earlier transaction features. | Merchant-level aggregates are implemented as separate feature views. |
| 09 | Early offset commits; idempotent sink before commits | Commit offsets after historical persistence and online publication. A source/version ledger handles recovery duplicates across those systems. | A different transactional sink protocol is introduced. |
| 10 | Redis online; PostgreSQL online | Use Supabase PostgreSQL for offline, online, and registry storage, following the user's choice. Real PostgreSQL/Feast integration tests check parity. | Measured online latency or contention exceeds the target. |
| 11 | Multiple writers; one writer | Serialize publication with a session advisory lock because the Feast PostgreSQL backend does not support concurrent writes to the same key. | Processing is partitioned with explicit ownership and tested concurrency. |
| 12 | Label-required source; independent labels | Remove the earlier source foreign key to daily labels. Future arrivals and interruption days must exist independently. | A different label lifecycle is specified. |
| 13 | Refit on arrivals; frozen artifacts | New values enter unknown buckets. New medians/vocabularies require a new immutable artifact version and explicit reprocessing. | A separate versioned adaptation policy is approved. |
