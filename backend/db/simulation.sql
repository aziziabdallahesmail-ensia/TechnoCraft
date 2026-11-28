-- Applied only by the simulation runner to its disposable database.
create schema if not exists simulation;
create table if not exists simulation.run (
    id text primary key,
    phase text not null default 'initializing',
    requested text not null default '',
    config jsonb not null,
    cursor integer not null default 0,
    event_time timestamp,
    current_day date,
    target_cutoff date,
    completed_through date,
    model_run_id uuid,
    heartbeat_at timestamptz not null default clock_timestamp(),
    error_code text,
    started_at timestamptz,
    finished_at timestamptz
);
create table if not exists simulation.inserted_rows (
    run_id text not null references simulation.run(id),
    csv_row integer not null,
    source_id bigint not null unique references public.training_transactions(id),
    committed_at timestamptz not null default clock_timestamp(),
    primary key(run_id,csv_row)
);
