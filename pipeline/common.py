"""공통 유틸: 경로, 설정, 상태 파일, 시간."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
CARDS_DIR = DOCS / "cards"
FEED_JSON = DOCS / "data" / "feed.json"
SEEN_JSON = ROOT / "data" / "seen.json"
STATE_JSON = ROOT / "data" / "state.json"

KST = timezone(timedelta(hours=9))
WEEKDAYS_KO = ["월", "화", "수", "목", "금", "토", "일"]


def now_kst() -> datetime:
    return datetime.now(KST)


def load_json(path: Path, default):
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_config() -> dict:
    return load_json(ROOT / "config.json", {})


def slot_of(dt: datetime) -> str:
    """아침(오전) / 저녁(오후) 회차."""
    return "아침" if dt.hour < 12 else "저녁"


def current_slot(now: datetime | None = None) -> datetime:
    """지금 만들어야 할 회차의 기준 시각. 예약 실행이 늦게 시작돼도 원래 회차로 센다.
    하루 1회(config daily)면 그날 언제 실행해도 그날 아침(08시) 회차다.
    하루 2회면 05:00~15:59는 그날 오전, 16:00~23:59는 그날 오후, 00:00~04:59는 전날 오후 회차다."""
    now = now or now_kst()
    if load_config().get("daily", False):
        return now.replace(hour=8, minute=0, second=0, microsecond=0)
    if 5 <= now.hour < 16:
        return now.replace(hour=8, minute=0, second=0, microsecond=0)
    if now.hour >= 16:
        return now.replace(hour=18, minute=0, second=0, microsecond=0)
    return (now - timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)


def post_id(dt: datetime) -> str:
    return dt.strftime("%Y%m%d") + ("-am" if dt.hour < 12 else "-pm")


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or "").strip() or default
