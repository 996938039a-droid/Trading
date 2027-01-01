-- Questions the owner asks in the online app. Their computer answers them with its own model.
create table public.chat_questions (
  id uuid primary key default gen_random_uuid(),
  symbol text check (symbol ~ '^[A-Z0-9&-]{1,20}$'),
  question text not null check (char_length(question) between 1 and 2000),
  history jsonb not null default '[]' check (pg_column_size(history) < 20000),
  status text not null default 'waiting' check (status in ('waiting', 'answering', 'done', 'failed')),
  answer text not null default '',
  thinking text not null default '',
  meta jsonb,
  unmatched jsonb,
  error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
alter table public.chat_questions enable row level security;
revoke all on public.chat_questions from anon, authenticated;
grant select on public.chat_questions to authenticated;
grant insert (symbol, question, history) on public.chat_questions to authenticated;
create policy "owner reads questions" on public.chat_questions for select to authenticated using (public.is_owner());
create policy "owner asks questions" on public.chat_questions for insert to authenticated with check (public.is_owner());
