> **Deployment note.** The prototype calls a hosted Gemini model and is disabled by default.
> The production target is a **local open-source LLM hosted at SATIM**, behind the same
> read-only views and policy, so that no question or query result leaves SATIM's
> infrastructure (Algerian data residency and banking secrecy).

# Ask the dashboard

The operator console includes a global read-only Q&A panel, backed by LangChain
`create_agent` and `ChatGoogleGenerativeAI`. PostgreSQL supplies its answers.
English, French and Algerian Darija (Latin and Arabic script) are supported.

Chat has its own scope. Dashboard filters and the current screen are not sent to
it. Questions without dates use all available history. Explicit periods and
follow-up references narrow that scope. Relative dates use the actual Algiers
calendar; historical activity is never presented as today's activity.

Conversation history lives in React memory. It survives navigation and closing
the panel, and clears on reload, sign-out or **New chat**. The browser sends up to
six recent exchanges. Chats are not stored in PostgreSQL or browser storage.
Gemini receives questions, bounded context, approved schemas and bounded query
results. LangSmith tracing is explicitly disabled, even when tracing environment
variables are present.

#> **Deployment note.** The prototype calls a hosted Gemini model and is disabled by default.
> The production target is a **local open-source LLM hosted at SATIM**, behind the same
> read-only views and policy, so that no question or query result leaves SATIM's
> infrastructure (Algerian data residency and banking secrecy).

# Configure

The feature defaults to disabled; monitoring works without Gemini credentials.

1. Set `GOOGLE_API_KEY` in the private `.env`. Override `ASSISTANT_MODEL` if needed;
   the default tool-capable Gemini model is `gemini-4-hydrogen`.
2. Generate a separate reader password. Set `ASSISTANT_DATABASE_URL` for host
   commands and `DOCKER_ASSISTANT_DATABASE_URL` for Compose, with the same dedicated
   login, password and database. `.env.example` has URL examples. Percent-encode
   reserved characters in URL passwords.
3. Run `technocraft setup` using normal setup credentials, or rebuild/start Compose.
   The initializer installs views, creates the reader login, grants membership in
   `technocraft_assistant_reader`, and sets default transactions to read-only.
   Existing unsafe logins are rejected; use a clean dedicated login. Existing
   passwords are not silently rotated.
4. Set `ASSISTANT_ENABLED=true` and restart/rebuild the API and frontend. Compose
   sends the Gemini key only to the API. Both assistant URLs must point to the
   same PostgreSQL database as monitoring.

For host development, from `backend/`:

```bash
uv sync --frozen
uv run --env-file ../.env technocraft setup
uv run --env-file ../.env technocraft serve
```

HTTP requests never create database objects or login credentials. Setting
`ASSISTANT_ENABLED=false` and restarting the API disables Q&A without changing data.

#> **Deployment note.** The prototype calls a hosted Gemini model and is disabled by default.
> The production target is a **local open-source LLM hosted at SATIM**, behind the same
> read-only views and policy, so that no question or query result leaves SATIM's
> infrastructure (Algerian data residency and banking secrecy).

# Data and execution boundaries

- `assistant.activity`: approved canonical transaction fields, including cleaned
  rows pending publication. Duplicates and quarantined records are excluded.
- `assistant.anomalies`: episodes and selected explanation fields from the latest
  completed database run. Missing runs or artifact detection mode mean unavailable
  detection, not zero episodes. Explanations describe the peak day.
- `assistant.data_status`: coverage, processing/publication timestamps, heartbeat
  and completed detection cutoff/run.

Views project approved columns. Raw source rows, card data, fingerprints, training
labels and arbitrary JSON payloads are inaccessible to the reader. A separate
non-login owner has narrowly scoped underlying read permissions and RLS policies.
Permission checks reject administrative privileges, ownership, underlying reads,
write permissions, unrelated memberships and schema creation before execution.

The approved view catalog is supplied directly to LangChain. The agent generates
SQL and invokes a combined tool that independently checks it with Gemini before
executing the exact checked statement. This removes model round trips for static
schema discovery and scheduling a separate checker. SQLGlot validates PostgreSQL
syntax, resolved tables/columns, expression types and allowed built-in functions.
Unknown constructs fail closed; model instructions do not enforce database access.

Each turn uses a read-only repeatable-read snapshot and pins preprocessing version
and completed detection run. Savepoints permit query correction. Limits are two
concurrent turns per API process, four agent model calls, three checker calls,
three execution calls, five seconds per SQL statement and sixty seconds per turn.
Gemini 3+ models use low reasoning effort. A simple question normally needs four
provider calls: scope classification, SQL generation, independent checking and
the final grounded answer. Each provider call has a thirty-second timeout with
one attempt (no SDK retries); the sixty-second total deadline still applies.
Evidence is capped at 100 rows per query
and 64 KiB per turn. Truncation is explicit; output limits do not truncate aggregate
inputs. Costly all-history queries should be narrowed by the user.

Out-of-scope questions, accusations, private-data requests and modifications receive
honest refusals. Local privacy checks run before Gemini; a structured classifier
handles paraphrases and mixed requests before database access. History and result
text are untrusted. Data answers require current-turn evidence IDs. Provider and
database failures are sanitized. Results render as text, never generated HTML.

#> **Deployment note.** The prototype calls a hosted Gemini model and is disabled by default.
> The production target is a **local open-source LLM hosted at SATIM**, behind the same
> read-only views and policy, so that no question or query result leaves SATIM's
> infrastructure (Algerian data residency and banking secrecy).

# API and validation

Both routes require the existing bearer token and return `Cache-Control: no-store`.
The browser uses `/api`; configured CORS supports GET and POST.

- `GET /assistant/status`: `{available, message, languages}`. Tests the reader
  without a Gemini call; provider credential validity is checked on use.
- `POST /assistant/ask`: `{question, history: [{role, content}]}`. Question limit:
  2,000 characters. History: six complete user/assistant exchanges, 6,000 characters
  per message, 24 KiB UTF-8 total. Extra fields and system/tool roles are rejected.
  Validation errors never echo request contents.
- Reply: `{status, language, answer, scope, evidence, freshness, links}`. Status:
  `answered`, `refused`, `clarification` or `no_data`. Evidence includes executed
  SQL, columns/rows and truncation flags. Links are constructed by the server.
- Invalid input returns 422 and missing authentication 401. Provider/turn timeouts
  return 504 with distinct `assistant_provider_timeout`/`assistant_timeout` codes;
  provider rate/quota limits return 429. Unavailable configuration, unsafe
  permissions, other provider failures and failed grounding return sanitized 503s.
  SQL/results appear as deliberate evidence, never exception text or app logs.

Provider errors never echo raw SDK messages. Local diagnostics log stage durations,
failure categories and exception class names without questions, SQL, result values
or credentials. `include_thoughts=false` only controls output visibility; explicit
low reasoning effort controls the latency tradeoff on supported Gemini models.

Offline tests: `uv run pytest -q tests/test_assistant.py`. PostgreSQL boundary tests
in `tests/test_assistant_database.py` require a disposable `TEST_DATABASE_URL` named
`technocraft_test*` and exercise real permissions and execution.
