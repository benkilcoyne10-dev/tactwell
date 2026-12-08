-- Active-install count sent by the Tactwell app (0.1.5 on).
-- One row per install per UTC day: a random id the app made for itself, and its version. No time, no address.
-- The app can only add a row; nobody reads rows through the Data API.
create table public.install_pings (
  install_id uuid not null,
  day date not null default ((now() at time zone 'utc')::date),
  version text not null check (char_length(version) <= 16 and version ~ '^[0-9]+(\.[0-9]+){1,3}$'),
  primary key (install_id, day)
);

alter table public.install_pings enable row level security;

-- only these two columns: the day is always the server's, so a client can't back-fill or fake other days
grant insert (install_id, version) on public.install_pings to anon;

create policy install_pings_insert on public.install_pings
  for insert to anon
  with check (true);

-- The daily numbers (run as the owner, e.g. from tactwell-site-report.ps1):
--   select day, count(*) as active from install_pings where day > current_date - 30 group by day order by day;
--   select count(distinct install_id) as active_7d from install_pings where day > current_date - 7;
--   select version, count(*) from install_pings where day = current_date group by version;
