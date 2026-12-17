"""사용법
  python -m pipeline build        수집 → 선별 → 카드 이미지 → 사이트 데이터 갱신
  python -m pipeline distribute   최신 회차를 텔레그램, 인스타에 게시 (중복 게시 방지)
  python -m pipeline refresh-ig   인스타 장기 토큰 갱신
"""
import sys
from datetime import datetime, timedelta

from .collect import collect
from .common import (CARDS_DIR, FEED_JSON, SEEN_JSON, STATE_JSON, load_config, load_json,
                     now_kst, post_id, save_json, slot_of)
from .curate import curate
from .instagram import post_instagram, refresh_token
from .media import prepare
from .render import render_post
from .telegram import post_telegram


def build() -> None:
    cfg = load_config()
    dt = now_kst()
    if load_json(STATE_JSON, {}).get(post_id(dt), {}).get("instagram"):
        print("[건너뜀] 이번 회차는 이미 인스타에 게시됨:", post_id(dt))
        return
    candidates = collect(cfg)
    print(f"[후보] {len(candidates)}건")

    result = curate(cfg, candidates)

    # 검토한 후보는 다시 보지 않도록 기록 (14일 보관)
    seen = load_json(SEEN_JSON, {})
    for c in candidates:
        seen[c["id"]] = dt.isoformat()
    cutoff = (dt - timedelta(days=14)).isoformat()
    save_json(SEEN_JSON, {k: v for k, v in seen.items() if v >= cutoff})

    if not result["cards"]:
        print("[결과] 이번 회차는 새 기능 발표 없음")
        return

    pid = post_id(dt)
    post = {"id": pid, "date": dt.strftime("%Y-%m-%d"), "slot": slot_of(dt),
            "caption_intro": result["caption_intro"], "question": result["question"],
            "cards": result["cards"], "dt": dt}
    medias = [prepare(c, f"{pid}-{i}") for i, c in enumerate(post["cards"], 1)]
    print("[미디어]", [m["kind"] for m in medias])
    post["images"] = render_post(post, cfg, CARDS_DIR, medias)
    del post["dt"]

    feed = load_json(FEED_JSON, {"meta": {}, "posts": []})
    feed["meta"] = {k: cfg.get(k, "") for k in ("brand", "tagline", "instagram_handle", "telegram_channel_url")}
    feed["posts"] = [p for p in feed["posts"] if p["id"] != post["id"]]
    feed["posts"].insert(0, post)
    save_json(FEED_JSON, feed)
    print(f"[결과] {post['id']} 카드 {len(post['cards'])}장 생성")


def distribute() -> None:
    cfg = load_config()
    feed = load_json(FEED_JSON, {"posts": []})
    state = load_json(STATE_JSON, {})

    # 최근 하루 안의 회차 중 아직 게시되지 않은 것을 오래된 순서로 모두 게시
    cutoff = (now_kst() - timedelta(days=1)).strftime("%Y-%m-%d")
    recent = [p for p in feed["posts"] if p["date"] >= cutoff]
    if not recent:
        print("게시할 회차 없음")
        return

    for post in reversed(recent):
        done = state.setdefault(post["id"], {})
        if not done.get("telegram"):
            done["telegram"] = post_telegram(post, cfg)
        if not done.get("instagram"):
            done["instagram"] = post_instagram(post, cfg)
        print("[게시 상태]", post["id"], done)
    save_json(STATE_JSON, state)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    {"build": build, "distribute": distribute, "refresh-ig": refresh_token}[cmd]()
