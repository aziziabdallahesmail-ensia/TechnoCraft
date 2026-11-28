-- Applied by bootstrap; no source data is rewritten. Views use their non-login owner's
-- SELECT policies, so the agent login never receives access to underlying tables.
create schema if not exists assistant;
revoke all on schema assistant from public;
do $$ begin
    if not exists (select from pg_roles where rolname='technocraft_assistant_owner') then
        create role technocraft_assistant_owner nologin;
    end if;
    if not exists (select from pg_roles where rolname='technocraft_assistant_reader') then
        create role technocraft_assistant_reader nologin;
    end if;
end $$;
grant usage on schema pipeline, assistant to technocraft_assistant_owner;
grant usage on schema assistant to technocraft_assistant_reader;
do $$ begin
    execute format('grant connect on database %I to technocraft_assistant_reader',
                   current_database());
end $$;
grant select(version,transaction_id,merchant_id,event_timestamp,transaction_day,amount,
             categories,source_split,created_at,published_at)
    on pipeline.cleaned_transactions to technocraft_assistant_owner;
grant select(version,processed_at) on pipeline.transaction_results to technocraft_assistant_owner;
grant select(consumer_group,heartbeat_at,state) on pipeline.worker_state
    to technocraft_assistant_owner;
grant select(id,version,state,completed_at,cutoff) on pipeline.detection_runs
    to technocraft_assistant_owner;
grant select(id,run_id,merchant_id,start_date,end_date,score,payload,explanation)
    on pipeline.detection_episodes to technocraft_assistant_owner;
do $$ declare target text; begin
    foreach target in array array['cleaned_transactions','transaction_results','worker_state',
                                  'detection_runs','detection_episodes'] loop
        if not exists (select from pg_policies where schemaname='pipeline'
                       and tablename=target and policyname='assistant_view_read') then
            execute format('create policy assistant_view_read on pipeline.%I for select '
                           'to technocraft_assistant_owner using (true)', target);
        end if;
    end loop;
end $$;

create or replace view assistant.activity with (security_barrier=true) as
select transaction_id,merchant_id,event_timestamp as timestamp,transaction_day,amount,
       categories->>'payment_channel' as payment_channel,
       categories->>'transaction_status' as transaction_status,
       categories->>'merchant_category' as merchant_category,source_split
from pipeline.cleaned_transactions
where version=current_setting('technocraft.assistant_version',true);

create or replace view assistant.anomalies with (security_barrier=true) as
select e.id,e.merchant_id,e.start_date,e.end_date,e.score,
       e.payload->>'anomaly_type' as anomaly_type,
       e.payload->>'criticality' as criticality,
       e.payload->>'engine_signal' as engine_signal,
       (e.payload->>'days')::integer as days,
       e.payload->>'merchant_category' as merchant_category,
       e.payload->>'source_split' as source_split,
       e.run_id::text as run_id,
       e.explanation->>'affected_indicator' as affected_indicator,
       (e.explanation->>'observed_value')::numeric as observed_value,
       (e.explanation->>'reference_value')::numeric as reference_value,
       e.explanation->>'explanation' as explanation,
       e.explanation->>'explanation_fr' as explanation_fr,
       e.explanation->>'recommended_action' as recommended_action,
       (e.explanation->>'estimated_impact_dzd')::numeric as estimated_impact_dzd,
       (e.explanation->>'explained_day')::date as explained_day
from pipeline.detection_episodes e
where current_setting('technocraft.assistant_detection_mode',true)='database'
and e.run_id=(select id from pipeline.detection_runs
              where version=current_setting('technocraft.assistant_version',true)
              and state='completed' order by completed_at desc,id desc limit 1);

create or replace view assistant.data_status with (security_barrier=true) as
select current_setting('technocraft.assistant_version',true) as version,
       a.coverage_start,a.coverage_end,a.latest_transaction_at,a.last_published_at,
       a.pending_publications,p.last_processed_at,w.heartbeat_at as worker_heartbeat_at,
       w.state as worker_state,r.id::text as detection_run_id,
       r.cutoff as detection_completed_through,r.completed_at as detection_completed_at
from (select min(transaction_day) as coverage_start,max(transaction_day) as coverage_end,
             max(event_timestamp) as latest_transaction_at,max(published_at) as last_published_at,
             count(*) filter (where published_at is null) as pending_publications
      from pipeline.cleaned_transactions
      where version=current_setting('technocraft.assistant_version',true)) a
cross join (select max(processed_at) as last_processed_at from pipeline.transaction_results
            where version=current_setting('technocraft.assistant_version',true)) p
left join pipeline.worker_state w
    on w.consumer_group=current_setting('technocraft.assistant_consumer_group',true)
left join lateral (select id,cutoff,completed_at from pipeline.detection_runs
                   where version=current_setting('technocraft.assistant_version',true)
                   and state='completed'
                   and current_setting('technocraft.assistant_detection_mode',true)='database'
                   order by completed_at desc,id desc limit 1) r on true;

alter view assistant.activity owner to technocraft_assistant_owner;
alter view assistant.anomalies owner to technocraft_assistant_owner;
alter view assistant.data_status owner to technocraft_assistant_owner;
revoke all on all tables in schema assistant from public;
grant select on assistant.activity,assistant.anomalies,assistant.data_status
    to technocraft_assistant_reader;
