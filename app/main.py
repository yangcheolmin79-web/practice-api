# =====================================================================
#  영업일지 백엔드 (FastAPI)
#  - 화면(Vercel) ↔ 이 서버(Render) ↔ DB(Supabase)
#  - Supabase 비밀 키는 이 서버에만 있음 (화면 코드에는 절대 안 들어감)
#  - 직원별 아이디·비밀번호 로그인
#      관리자(admin): 전체 일지 보기 + 직원 계정 관리
#      직원(staff)  : 자기 일지만 보기·쓰기
#  - 맨 처음 관리자 계정은 APP_PASSWORD(설치 비밀번호)로 한 번만 만들 수 있음
# =====================================================================
import base64
import hashlib
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from supabase import Client, create_client

load_dotenv()  # 내 컴퓨터에서 돌릴 때만 .env 파일을 읽음 (Render에서는 환경변수 사용)

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")
SETUP_KEY = os.getenv("APP_PASSWORD", "")      # 첫 관리자 만들 때만 쓰는 설치 비밀번호
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "ALLOWED_ORIGINS",
        "https://practice-ten-tau.vercel.app,http://localhost:5178,http://127.0.0.1:5178",
    ).split(",")
    if o.strip()
]
SESSION_DAYS = 7       # 로그인 유지 기간
MAX_FAIL = 5           # 비밀번호 연속 실패 허용 횟수
LOCK_MINUTES = 10      # 넘으면 잠그는 시간
PW_ITER = 310_000      # 비밀번호 암호화 반복 횟수

app = FastAPI(title="영업일지 API", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,          # 허락한 사이트에서만 부를 수 있음
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)


# ---------- DB 도우미 ----------
def db_error(exc: Exception) -> HTTPException:
    """DB 오류 → 원인을 짧게 알려주는 메시지로 (비밀 키는 안 나감)"""
    msg = str(getattr(exc, "message", None) or exc)
    code = str(getattr(exc, "code", "") or "")
    hint = ""
    if code in ("PGRST205", "42P01") or "find the table" in msg or "does not exist" in msg:
        hint = " → Supabase SQL Editor에서 schema.sql / schema_login.sql 을 실행했는지 확인"
    elif "permission denied" in msg:
        hint = " → SQL 맨 아래 grant 명령을 실행했는지 확인"
    elif "Invalid API key" in msg or "JWT" in msg or code in ("401", "PGRST301"):
        hint = " → SUPABASE_SERVICE_KEY가 secret 키(sb_secret_...)인지 확인"
    return HTTPException(500, f"DB 오류: {msg[:200]}{hint}")


def run(query) -> list:
    """DB 요청 실행. 실패하면 이유를 담아 돌려줌"""
    try:
        return query.execute().data or []
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise db_error(exc)


_db: Optional[Client] = None


def db() -> Client:
    global _db
    if _db is None:
        if not SUPABASE_URL or not SUPABASE_KEY:
            raise HTTPException(500, "서버 설정이 안 됐어요 (SUPABASE_URL / SUPABASE_SERVICE_KEY)")
        try:
            _db = create_client(SUPABASE_URL.strip(), SUPABASE_KEY.strip())
        except Exception as exc:  # noqa: BLE001
            raise db_error(exc)
    return _db


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    """DB에 넘길 시간 글자 (주소에 + 기호가 안 들어가게 Z 사용)"""
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------- 비밀번호·로그인 도우미 ----------
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, PW_ITER)
    return f"pbkdf2_sha256${PW_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, iters, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt), int(iters))
        return secrets.compare_digest(calc, base64.b64decode(h))
    except Exception:  # noqa: BLE001
        return False


_DUMMY_HASH = hash_password(secrets.token_hex(8))  # 없는 아이디도 같은 시간 걸리게


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    run(db().table("app_sessions").delete().eq("user_id", user_id).lt("expires_at", iso(now())))
    run(db().table("app_sessions").insert({
        "token_hash": token_hash(token),
        "user_id": user_id,
        "expires_at": iso(now() + timedelta(days=SESSION_DAYS)),
    }))
    return token


def public_user(u: dict) -> dict:
    return {"id": u["id"], "loginId": u["login_id"], "name": u["name"], "role": u["role"], "active": u["active"]}


def bearer(authorization: str) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "로그인이 필요해요")
    return authorization[7:].strip()


def current_user(authorization: str = Header(default="")) -> dict:
    """요청에 붙은 로그인 표(토큰)로 누구인지 확인"""
    th = token_hash(bearer(authorization))
    rows = run(
        db().table("app_sessions").select("user_id, app_users(*)")
        .eq("token_hash", th).gt("expires_at", iso(now())).limit(1)
    )
    u = rows[0].get("app_users") if rows else None
    if not u or not u.get("active"):
        raise HTTPException(401, "로그인이 만료됐어요. 다시 로그인해 주세요")
    return u


def admin_user(u: dict = Depends(current_user)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "관리자만 할 수 있어요")
    return u


# ---------- 들어오는 데이터 모양 ----------
def LoginId():
    return Field(pattern=r"^[a-zA-Z0-9._-]{3,30}$", description="영문·숫자 3~30자")


def Password():
    return Field(min_length=8, max_length=200)

Role = Literal["admin", "staff"]


class LoginIn(BaseModel):
    loginId: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


class SetupIn(BaseModel):
    setupKey: str = Field(min_length=1, max_length=200)
    loginId: str = LoginId()
    name: str = Field(min_length=1, max_length=30)
    password: str = Password()


class PasswordIn(BaseModel):
    current: str = Field(min_length=1, max_length=200)
    new: str = Password()


class UserIn(BaseModel):
    loginId: str = LoginId()
    name: str = Field(min_length=1, max_length=30)
    role: Role = "staff"
    password: str = Password()


class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=30)
    role: Optional[Role] = None
    active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=200)

    @field_validator("password", mode="before")
    @classmethod
    def blank_to_none(cls, v):
        return None if v in ("", None) else v


JType = Literal["신규방문", "상담", "전화상담", "시승", "견적", "계약", "출고", "사후관리"]
JResult = Literal["진행중", "계약", "보류", "실패"]


class JournalIn(BaseModel):
    date: date
    time: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    type: JType
    target: str = Field(min_length=1, max_length=50)       # 상담 대상
    phone: str = Field(default="", max_length=30)
    cust: str = Field(default="", max_length=20)           # 고객 구분
    channel: str = Field(default="", max_length=30)        # 방문 경로
    car: str = Field(default="", max_length=30)
    testCar: str = Field(default="", max_length=50)        # 시승 차량
    grade: str = Field(default="", max_length=20)          # 구매 가능성
    result: JResult = "진행중"
    content: str = Field(default="", max_length=2000)
    nextDate: Optional[date] = None
    nextAction: str = Field(default="", max_length=200)

    # 화면에서 빈칸("")으로 오면 '없음'으로 처리
    @field_validator("time", "nextDate", mode="before")
    @classmethod
    def blank_to_none(cls, v):
        return None if v in ("", None) else v

    @field_validator("target", "phone", "cust", "channel", "car", "testCar", "grade", "content", "nextAction", mode="before")
    @classmethod
    def strip_text(cls, v):
        return (v or "").strip()

    def to_row(self) -> dict:
        return {
            "visit_date": self.date.isoformat(),
            "visit_time": self.time,
            "type": self.type,
            "target": self.target,
            "phone": self.phone,
            "cust": self.cust,
            "channel": self.channel,
            "car": self.car,
            "test_car": self.testCar,
            "grade": self.grade,
            "result": self.result,
            "content": self.content,
            "next_date": self.nextDate.isoformat() if self.nextDate else None,
            "next_action": self.nextAction,
        }


def to_api(r: dict) -> dict:
    """DB 한 줄 → 화면에서 쓰는 모양"""
    return {
        "id": r["id"],
        "date": r["visit_date"],
        "time": (r.get("visit_time") or "")[:5],
        "type": r["type"],
        "target": r["target"],
        "phone": r.get("phone") or "",
        "cust": r.get("cust") or "",
        "channel": r.get("channel") or "",
        "car": r.get("car") or "",
        "testCar": r.get("test_car") or "",
        "grade": r.get("grade") or "",
        "result": r["result"],
        "content": r.get("content") or "",
        "nextDate": r.get("next_date") or "",
        "nextAction": r.get("next_action") or "",
        "userId": r.get("user_id") or "",
        "author": (r.get("app_users") or {}).get("name") or "",
    }


JOURNAL_SELECT = "*, app_users(name)"


# =====================================================================
#  주소(API)
# =====================================================================
@app.get("/health")
def health():
    """서버가 살아있는지 확인용 (로그인 필요 없음, 데이터 없음)"""
    return {"ok": True}


# ---------- 로그인 ----------
@app.get("/auth/status")
def auth_status():
    """첫 관리자 계정을 만들어야 하는지"""
    return {"needsSetup": not run(db().table("app_users").select("id").limit(1))}


@app.post("/auth/setup")
def auth_setup(body: SetupIn):
    """맨 처음 한 번만: 설치 비밀번호(APP_PASSWORD)로 관리자 계정 만들기"""
    if not SETUP_KEY:
        raise HTTPException(500, "서버에 APP_PASSWORD(설치 비밀번호)가 설정 안 됐어요")
    if not secrets.compare_digest(body.setupKey.encode(), SETUP_KEY.encode()):
        raise HTTPException(401, "설치 비밀번호가 틀렸어요")
    if run(db().table("app_users").select("id").limit(1)):
        raise HTTPException(409, "이미 계정이 있어요. 로그인해 주세요")
    u = run(db().table("app_users").insert({
        "login_id": body.loginId.lower(),
        "name": body.name.strip(),
        "role": "admin",
        "password_hash": hash_password(body.password),
    }))[0]
    return {"token": new_session(u["id"]), "user": public_user(u)}


@app.post("/auth/login")
def auth_login(body: LoginIn):
    rows = run(db().table("app_users").select("*").eq("login_id", body.loginId.strip().lower()).limit(1))
    u = rows[0] if rows else None

    locked = parse_time(u.get("locked_until")) if u else None
    if locked and locked > now():
        mins = max(1, int((locked - now()).total_seconds() // 60) + 1)
        raise HTTPException(429, f"비밀번호를 여러 번 틀려서 잠겼어요. {mins}분 뒤에 다시 해 주세요")

    ok = check_password(body.password, u["password_hash"] if u else _DUMMY_HASH)
    if not u or not ok:
        if u:
            fails = (u.get("failed_count") or 0) + 1
            upd = {"failed_count": fails}
            if fails >= MAX_FAIL:
                upd = {"failed_count": 0, "locked_until": iso(now() + timedelta(minutes=LOCK_MINUTES))}
            run(db().table("app_users").update(upd).eq("id", u["id"]))
        raise HTTPException(401, "아이디 또는 비밀번호가 틀렸어요")
    if not u["active"]:
        raise HTTPException(403, "사용 중지된 계정이에요. 관리자에게 문의해 주세요")

    run(db().table("app_users").update({"failed_count": 0, "locked_until": None}).eq("id", u["id"]))
    return {"token": new_session(u["id"]), "user": public_user(u)}


@app.post("/auth/logout", status_code=204)
def auth_logout(authorization: str = Header(default="")):
    try:
        run(db().table("app_sessions").delete().eq("token_hash", token_hash(bearer(authorization))))
    except HTTPException:
        pass
    return Response(status_code=204)


@app.get("/auth/me")
def auth_me(u: dict = Depends(current_user)):
    return public_user(u)


@app.post("/auth/password", status_code=204)
def change_password(body: PasswordIn, u: dict = Depends(current_user), authorization: str = Header(default="")):
    """내 비밀번호 바꾸기 (다른 기기 로그인은 모두 풀림)"""
    if not check_password(body.current, u["password_hash"]):
        raise HTTPException(400, "지금 비밀번호가 틀렸어요")
    run(db().table("app_users").update({"password_hash": hash_password(body.new)}).eq("id", u["id"]))
    run(db().table("app_sessions").delete().eq("user_id", u["id"]).neq("token_hash", token_hash(bearer(authorization))))
    return Response(status_code=204)


# ---------- 직원 계정 관리 (관리자만) ----------
@app.get("/users")
def list_users(_: dict = Depends(admin_user)):
    rows = run(db().table("app_users").select("*").order("created_at"))
    return [public_user(r) for r in rows]


@app.post("/users", status_code=201)
def create_user(body: UserIn, _: dict = Depends(admin_user)):
    lid = body.loginId.lower()
    if run(db().table("app_users").select("id").eq("login_id", lid).limit(1)):
        raise HTTPException(409, "이미 있는 아이디예요")
    u = run(db().table("app_users").insert({
        "login_id": lid,
        "name": body.name.strip(),
        "role": body.role,
        "password_hash": hash_password(body.password),
    }))[0]
    return public_user(u)


@app.put("/users/{user_id}")
def update_user(user_id: UUID, body: UserUpdate, me: dict = Depends(admin_user)):
    uid = str(user_id)
    if uid == me["id"] and (body.role == "staff" or body.active is False):
        raise HTTPException(400, "본인 계정은 관리자 해제·사용 중지를 할 수 없어요")
    upd: dict = {}
    if body.name is not None:
        upd["name"] = body.name.strip()
    if body.role is not None:
        upd["role"] = body.role
    if body.active is not None:
        upd["active"] = body.active
    if body.password:
        upd |= {"password_hash": hash_password(body.password), "failed_count": 0, "locked_until": None}
    if not upd:
        raise HTTPException(400, "바꿀 내용이 없어요")
    rows = run(db().table("app_users").update(upd).eq("id", uid))
    if not rows:
        raise HTTPException(404, "그 계정을 못 찾았어요")
    # 비밀번호를 바꾸거나 사용 중지하면 그 사람 로그인은 풀림
    if body.password or body.active is False:
        run(db().table("app_sessions").delete().eq("user_id", uid))
    return public_user(rows[0])


# ---------- 영업일지 ----------
def get_owned(item_id: UUID, u: dict) -> dict:
    """그 기록을 찾고, 직원이면 본인 것인지 확인"""
    rows = run(db().table("journal").select("id, user_id").eq("id", str(item_id)).limit(1))
    if not rows:
        raise HTTPException(404, "그 기록을 못 찾았어요")
    if u["role"] != "admin" and rows[0].get("user_id") != u["id"]:
        raise HTTPException(403, "본인이 쓴 일지만 고칠 수 있어요")
    return rows[0]


@app.get("/journal")
def list_journal(
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    u: dict = Depends(current_user),
):
    q = db().table("journal").select(JOURNAL_SELECT)
    if u["role"] != "admin":
        q = q.eq("user_id", u["id"])          # 직원은 자기 일지만
    if date_from:
        q = q.gte("visit_date", date_from.isoformat())
    if date_to:
        q = q.lte("visit_date", date_to.isoformat())
    rows = run(q.order("visit_date", desc=True).order("visit_time", desc=True).limit(5000))
    return [to_api(r) for r in rows]


@app.post("/journal", status_code=201)
def create_journal(item: JournalIn, u: dict = Depends(current_user)):
    row = run(db().table("journal").insert(item.to_row() | {"user_id": u["id"]}))[0]
    return to_api(row | {"app_users": {"name": u["name"]}})


@app.put("/journal/{item_id}")
def update_journal(item_id: UUID, item: JournalIn, u: dict = Depends(current_user)):
    get_owned(item_id, u)
    run(db().table("journal").update(item.to_row() | {"updated_at": iso(now())}).eq("id", str(item_id)))
    rows = run(db().table("journal").select(JOURNAL_SELECT).eq("id", str(item_id)).limit(1))
    return to_api(rows[0])


@app.delete("/journal/{item_id}", status_code=204)
def delete_journal(item_id: UUID, u: dict = Depends(current_user)):
    get_owned(item_id, u)
    run(db().table("journal").delete().eq("id", str(item_id)))
    return Response(status_code=204)
