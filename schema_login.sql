-- =====================================================================
--  로그인 기능용 표 추가 (이미 schema.sql 을 실행한 프로젝트에 한 번만 실행)
--  Supabase → SQL Editor → 아래 전체 붙여넣고 Run
-- =====================================================================

-- 직원 계정
create table if not exists public.app_users (
  id             uuid primary key default gen_random_uuid(),
  login_id       text        not null unique,          -- 아이디 (소문자)
  name           text        not null,                 -- 이름
  role           text        not null default 'staff' check (role in ('admin','staff')),  -- 관리자/직원
  password_hash  text        not null,                 -- 비밀번호는 암호화해서만 저장
  active         boolean     not null default true,    -- 사용 중지 여부
  failed_count   int         not null default 0,       -- 연속으로 틀린 횟수
  locked_until   timestamptz,                          -- 여러 번 틀리면 잠깐 잠금
  created_at     timestamptz not null default now()
);

-- 로그인 상태(세션)
create table if not exists public.app_sessions (
  token_hash  text primary key,
  user_id     uuid not null references public.app_users(id) on delete cascade,
  expires_at  timestamptz not null,
  created_at  timestamptz not null default now()
);
create index if not exists app_sessions_user_idx on public.app_sessions (user_id);

-- 영업일지에 "누가 썼는지" 칸 추가
alter table public.journal add column if not exists user_id uuid references public.app_users(id);
create index if not exists journal_user_idx on public.journal (user_id);

-- 보안: 백엔드 서버(secret 키)로만 접근
alter table public.app_users    enable row level security;
alter table public.app_sessions enable row level security;
grant select, insert, update, delete on table public.app_users, public.app_sessions to service_role;
