-- Run once in the Supabase SQL Editor as the project owner.
-- V3 deliberately uses a separate private bucket and head from V1/V2.
insert into storage.buckets(id,name,public,file_size_limit)
values ('shoopy-hybrid-v3','shoopy-hybrid-v3',false,52428800)
on conflict(id) do update set public=false,file_size_limit=52428800;
create table if not exists public.shoopy_v3_head (
 id integer primary key check(id=1),
 pointer jsonb
);
insert into public.shoopy_v3_head(id,pointer) values(1,null) on conflict(id) do nothing;
alter table public.shoopy_v3_head enable row level security;
revoke all on public.shoopy_v3_head from public,anon,authenticated;
grant select,update on public.shoopy_v3_head to service_role;
-- Atomic compare-and-swap: concurrent writers cannot overwrite another revision.
create or replace function public.shoopy_v3_publish(expected_token text,next_pointer jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare n integer;
begin
 if next_pointer is null or next_pointer->>'token' is null then raise exception 'Invalid pointer'; end if;
 update public.shoopy_v3_head set pointer=next_pointer
 where id=1 and (pointer->>'token') is not distinct from expected_token;
 get diagnostics n = row_count;
 return n=1;
end;
$$;
revoke all on function public.shoopy_v3_publish(text,jsonb) from public,anon,authenticated;
grant execute on function public.shoopy_v3_publish(text,jsonb) to service_role;
