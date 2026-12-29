-- Idempotent /save: a re-sent entry carries the same client_id and is not inserted twice.
alter table public.entries add column if not exists client_id text;
create unique index if not exists entries_client_id_key on public.entries (client_id);
