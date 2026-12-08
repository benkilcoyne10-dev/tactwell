-- One row per click on the site's Download button. No visitor data: only when it happened.
-- The download page reads this month's count to decide whether to serve the file here or from GitHub.
create table public.downloads (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now()
);
alter table public.downloads enable row level security;
grant insert on public.downloads to anon;
grant select (id, created_at) on public.downloads to anon;
create policy downloads_insert on public.downloads for insert to anon with check (true);
create policy downloads_read on public.downloads for select to anon using (true);
