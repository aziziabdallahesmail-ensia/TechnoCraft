-- Correct source amounts only. Rebuild derived features separately after this commits.
-- Safe to rerun: positive amounts, zeroes, NULLs and all other columns stay unchanged.
begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

with corrected as (
    update public.training_transactions
    set amount = abs(amount)
    where amount < 0
    returning 1
)
select count(*) as corrected_negative_amounts from corrected;

commit;
