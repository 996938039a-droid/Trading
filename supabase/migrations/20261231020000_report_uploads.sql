-- A private place for the annual report PDFs the owner uploads.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('reports', 'reports', false, 52428800, array['application/pdf']);
create policy "owner reads reports" on storage.objects for select to authenticated
  using (bucket_id = 'reports' and public.is_owner());
create policy "owner uploads reports" on storage.objects for insert to authenticated
  with check (bucket_id = 'reports' and public.is_owner() and name ~ '^[A-Z0-9&-]+-FY[0-9]{4}\.pdf$');
create policy "owner replaces reports" on storage.objects for update to authenticated
  using (bucket_id = 'reports' and public.is_owner())
  with check (bucket_id = 'reports' and public.is_owner() and name ~ '^[A-Z0-9&-]+-FY[0-9]{4}\.pdf$');
