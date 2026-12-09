# 영업일지 백엔드 (FastAPI + Supabase + Render)

```
영업일지 화면(Vercel)  →  이 서버(Render, 파이썬)  →  DB(Supabase)
```

- 직원마다 **아이디·비밀번호로 로그인**. 로그인한 사람만 DB를 읽고 써.
  - 관리자: 전체 일지 보기 + 직원 계정 관리 / 직원: 자기 일지만
  - 비밀번호는 암호화해서 저장, 5번 틀리면 10분 잠금, 로그인은 7일 유지
- `APP_PASSWORD`는 **첫 관리자 계정 만들 때 한 번만** 쓰는 설치 비밀번호
- Supabase 비밀 키는 **이 서버(Render)에만** 넣어. 화면 코드·깃에는 절대 안 들어가.

## 파일 설명
| 파일 | 하는 일 |
|---|---|
| `app/main.py` | 서버 본체 (목록·추가·수정·삭제) |
| `schema.sql` | Supabase에 영업일지 표 만드는 명령 |
| `schema_login.sql` | 로그인용 표(계정·로그인 상태) 만드는 명령 |
| `requirements.txt` | 서버에 깔 파이썬 도구 목록 |
| `render.yaml` | Render 자동 설정 (이 폴더가 저장소 맨 위일 때) |
| `.env.example` | 비밀 값 적는 양식 (진짜 값은 `.env`에, 깃에는 안 올라감) |

---

## 1단계. Supabase (DB)
1. supabase.com → 새 프로젝트 만들기 (지역: **Northeast Asia (Seoul)** 추천)
2. 왼쪽 **SQL Editor** → `schema.sql` 내용 전체 붙여넣기 → **Run**
3. **Project Settings → API** 에서 두 개 복사해 두기
   - Project URL → `SUPABASE_URL`
   - **secret** 키 (예전 이름 `service_role`) → `SUPABASE_SERVICE_KEY`
   - ⚠️ `anon` / `publishable` 키 아님. secret 키는 DB 전체 권한이라 남한테 보이면 안 돼.

## 2단계. Render (서버)
1. 이 폴더를 깃허브에 올리기
2. render.com → **New → Web Service** → 저장소 선택
3. 설정
   | 항목 | 값 |
   |---|---|
   | Root Directory | 이 폴더가 저장소 안 하위 폴더면 `journal-backend`, 맨 위면 비워두기 |
   | Runtime | Python |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
   | Instance Type | Free |
4. **Environment** 에 4개 넣기
   | 이름 | 값 |
   |---|---|
   | `SUPABASE_URL` | 1단계에서 복사한 주소 |
   | `SUPABASE_SERVICE_KEY` | 1단계 secret 키 |
   | `APP_PASSWORD` | 직접 정한 비밀번호 (길고 어렵게) |
   | `ALLOWED_ORIGINS` | `https://practice-ten-tau.vercel.app` |
5. 배포 끝나면 `https://(이름).onrender.com/health` 열어서 `{"ok":true}` 나오면 성공
6. `https://(이름).onrender.com/docs` 에서 주소 목록 확인 가능

## 3단계. 화면 연결
`../js/journal.js` 맨 위의
```js
const JOURNAL_API = '';
```
따옴표 안에 Render 주소 넣기 (예: `'https://journal-api-xxxx.onrender.com'`).
비워두면 예전처럼 브라우저에만 저장돼.

---

## 주소(API) 목록
| 방식 | 주소 | 누가 |
|---|---|---|
| GET | `/health` | 누구나 (서버 살아있나 확인) |
| GET | `/auth/status` | 누구나 (첫 관리자 만들어야 하나) |
| POST | `/auth/setup` | 계정이 하나도 없을 때만 (설치 비밀번호 필요) |
| POST | `/auth/login` / `/auth/logout` | 로그인 / 로그아웃 |
| GET | `/auth/me` | 로그인한 사람 |
| POST | `/auth/password` | 내 비밀번호 바꾸기 |
| GET·POST | `/users` | 관리자 (직원 목록·추가) |
| PUT | `/users/{id}` | 관리자 (이름·권한·사용중지·비밀번호 초기화) |
| GET·POST | `/journal` | 로그인한 사람 (직원은 자기 것만) |
| PUT·DELETE | `/journal/{id}` | 쓴 본인 또는 관리자 |

로그인하면 받는 토큰을 헤더 `Authorization: Bearer 토큰` 으로 보냄.

## 알아둘 점
- **Render 무료**: 15분 동안 안 쓰면 잠들어. 다시 열 때 첫 로딩이 **30초~1분** 걸려.
- **Supabase 무료**: 7일 동안 아무도 안 쓰면 프로젝트가 일시정지돼. 대시보드에서 다시 켜면 됨 (데이터는 남아 있음).
- 고객 이름·연락처가 실제로 들어가는 순간 **개인정보**야. 비밀번호는 직원끼리만 공유하고, 퇴사자 생기면 Render에서 `APP_PASSWORD` 바꿔.

## 내 컴퓨터에서 돌려보기 (선택)
파이썬 3.12 설치 후:
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # 그다음 .env 값 채우기
uvicorn app.main:app --reload
```
→ http://127.0.0.1:8000/docs
