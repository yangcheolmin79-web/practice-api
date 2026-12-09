-- =====================================================================
--  영업일지 표 만들기
--  Supabase → SQL Editor → 아래 전체 붙여넣고 Run
-- =====================================================================
create table if not exists public.journal (
  id           uuid primary key default gen_random_uuid(),
  visit_date   date        not null,                 -- 날짜
  visit_time   time,                                 -- 시간
  type         text        not null check (type in ('신규방문','상담','전화상담','시승','견적','계약','출고','사후관리')),
  target       text        not null,                 -- 상담 대상(고객 이름)
  phone        text        not null default '',
  cust         text        not null default '',      -- 고객 구분
  channel      text        not null default '',      -- 방문 경로
  car          text        not null default '',      -- 관심 차종
  test_car     text        not null default '',      -- 시승 차량
  grade        text        not null default '',      -- 구매 가능성
  result       text        not null default '진행중' check (result in ('진행중','계약','보류','실패')),
  content      text        not null default '',      -- 상담 내용
  next_date    date,                                 -- 다음 연락일
  next_action  text        not null default '',      -- 다음 할 일
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);

create index if not exists journal_visit_date_idx on public.journal (visit_date desc);
create index if not exists journal_next_date_idx  on public.journal (next_date);

-- 보안: 이 표는 "백엔드 서버(비밀 키)"로만 읽고 쓸 수 있게 잠금
-- (정책을 하나도 안 만들면 공개 키로는 아무것도 못 봄)
alter table public.journal enable row level security;

-- 백엔드 서버(secret 키 = service_role)에만 읽기·쓰기 권한 주기
-- (최근 Supabase 프로젝트는 표 권한을 자동으로 안 줘서 꼭 필요)
grant usage on schema public to service_role;
grant select, insert, update, delete on table public.journal to service_role;
