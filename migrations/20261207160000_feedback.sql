-- Feedback and new-version sign-ups sent from the public page.
-- Visitors can only add a row; nobody reads rows through the Data API.
create table public.feedback (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  kind text not null check (kind in ('feedback', 'updates')),
  message text check (char_length(message) <= 2000),
  email text check (email is null or (char_length(email) <= 254 and email like '%_@_%.__%')),
  check (coalesce(char_length(message), 0) > 0 or email is not null)
);

alter table public.feedback enable row level security;

grant insert (kind, message, email) on public.feedback to anon;

create policy feedback_insert on public.feedback
  for insert to anon
  with check (true);
