# =====================================================================
#  영업일지 백엔드 (FastAPI)
#  - 화면(Vercel) ↔ 이 서버(Render) ↔ DB(Supabase)
#  - Supabase 비밀 키는 이 서버에만 있음 (화면 코드에는 절대 안 들어감)
#  - 요청마다 "X-App-Password" 비밀번호를 확인함
# =====================================================================
import os
import secrets
from datetime import date, datetime, timezone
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
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "ALLOWED_ORIGINS",
        "https://practice-ten-tau.vercel.app,http://localhost:5178,http://127.0.0.1:5178",
    ).split(",")
    if o.strip()
]
TABLE = "journal"

app = FastAPI(title="영업일지 API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,          # 허락한 사이트에서만 부를 수 있음
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-App-Password"],
)

def db_error(exc: Exception) -> HTTPException:
    """DB 오류 → 원인을 짧게 알려주는 메시지로 (비밀 키는 안 나감)"""
    msg = str(getattr(exc, "message", None) or exc)
    code = str(getattr(exc, "code", "") or "")
    hint = ""
    if code == "PGRST205" or ("journal" in msg and "find" in msg):
        hint = " → Supabase SQL Editor에서 schema.sql을 실행했는지 확인"
    elif "Invalid API key" in msg or "JWT" in msg or "nvalid" in msg and "key" in msg or code in ("401", "PGRST301"):
        hint = " → SUPABASE_SERVICE_KEY가 secret 키(sb_secret_...)인지 확인"
    return HTTPException(500, f"DB 오류: {msg[:200]}{hint}")


def run(query) -> list:
    """DB 요청 실행. 실패하면 이유를 담아 돌려줌"""
    try:
        return query.execute().data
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


def check_password(x_app_password: str = Header(default="")) -> None:
    # 비밀번호를 안 정해 두면 아무도 못 들어오게 (실수로 열려 있는 것 방지)
    if not APP_PASSWORD:
        raise HTTPException(500, "서버 비밀번호(APP_PASSWORD)가 설정 안 됐어요")
    if not secrets.compare_digest(x_app_password.encode(), APP_PASSWORD.encode()):
        raise HTTPException(401, "비밀번호가 틀렸어요")


# ---------- 들어오는 데이터 모양 (화면에서 쓰는 이름 그대로) ----------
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
    }


# ---------- 주소(API) ----------
@app.get("/health")
def health():
    """서버가 살아있는지 확인용 (비밀번호 필요 없음, 데이터 없음)"""
    return {"ok": True}


@app.get("/journal", dependencies=[Depends(check_password)])
def list_journal(
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
):
    q = db().table(TABLE).select("*")
    if date_from:
        q = q.gte("visit_date", date_from.isoformat())
    if date_to:
        q = q.lte("visit_date", date_to.isoformat())
    rows = run(q.order("visit_date", desc=True).order("visit_time", desc=True).limit(5000))
    return [to_api(r) for r in rows]


@app.post("/journal", status_code=201, dependencies=[Depends(check_password)])
def create_journal(item: JournalIn):
    rows = run(db().table(TABLE).insert(item.to_row()))
    return to_api(rows[0])


@app.put("/journal/{item_id}", dependencies=[Depends(check_password)])
def update_journal(item_id: UUID, item: JournalIn):
    row = item.to_row() | {"updated_at": datetime.now(timezone.utc).isoformat()}
    rows = run(db().table(TABLE).update(row).eq("id", str(item_id)))
    if not rows:
        raise HTTPException(404, "그 기록을 못 찾았어요")
    return to_api(rows[0])


@app.delete("/journal/{item_id}", status_code=204, dependencies=[Depends(check_password)])
def delete_journal(item_id: UUID):
    rows = run(db().table(TABLE).delete().eq("id", str(item_id)))
    if not rows:
        raise HTTPException(404, "그 기록을 못 찾았어요")
    return Response(status_code=204)
