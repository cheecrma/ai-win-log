"""사용법
  python -m pipeline build        수집 → 선별 → 카드 이미지 → 사이트 데이터 갱신
  python -m pipeline distribute   최신 회차를 텔레그램, 인스타에 게시 (중복 게시 방지)
  python -m pipeline refresh-ig   인스타 장기 토큰 갱신
  python -m pipeline rerender ID  이미 만든 회차(예: 20261217-am)의 카드를 다시 그리고 다시 게시 대기로 돌림
  python -m pipeline rebuild ID   그 회차를 후보 수집부터 다시 만들고 다시 게시 대기로 돌림
"""
import sys
from datetime import datetime, timedelta

from .common import KST, env

from .collect import collect
from .common import (CARDS_DIR, FEED_JSON, SEEN_JSON, STATE_JSON, current_slot, load_config, load_json,
                     now_kst, post_id, save_json, slot_of)
from .curate import curate
from .instagram import (build_caption, comment_latest, comment_sources, find_posted, post_instagram, post_reel,
                        refresh_token)
from .media import prepare, probe_videos, scroll_fill
from .render import render_post, render_reel
from .telegram import post_telegram


def _slot_time(pid: str) -> datetime:
    """회차 ID(20261217-am)를 그 회차 시각으로 바꾼다."""
    day, half = pid.split("-")
    return datetime(int(day[:4]), int(day[4:6]), int(day[6:8]), 8 if half == "am" else 18, tzinfo=KST)


def rebuild(pid: str) -> None:
    state = load_json(STATE_JSON, {})
    state.pop(pid, None)
    save_json(STATE_JSON, state)
    build(at=_slot_time(pid), fresh=True)


def build(at: datetime | None = None, fresh: bool = False) -> None:
    cfg = load_config()
    dt = at or current_slot()
    print("[회차]", post_id(dt))
    if load_json(STATE_JSON, {}).get(post_id(dt), {}).get("instagram"):
        print("[건너뜀] 이번 회차는 이미 인스타에 게시됨:", post_id(dt))
        return
    candidates = collect(cfg, ignore_seen=fresh)
    print(f"[후보] {len(candidates)}건")
    if not candidates:
        print("[결과] 새 글이 없어 이번 회차는 건너뜀")
        return

    # 최근 3일 안에 소개한 제품은 다시 고르지 않도록 알려준다
    since = (dt - timedelta(days=3)).strftime("%Y-%m-%d")
    recent = [c["product"] for p in load_json(FEED_JSON, {"posts": []})["posts"]
              if p["date"] >= since for c in p["cards"]]
    if cfg.get("video_only"):
        probe_videos(candidates)
    result = curate(cfg, candidates, recent)
    print("[선별]", [("영상" if c.get("videos") or c.get("video_file_url") else "없음") + ":" + c["product"]
                     for c in result["cards"]])
    used_ids: set[str] = set()

    def mark_seen() -> None:
        # 실제로 쓴 글(과 영상, 화면 모두 못 구한 글)만 다시 보지 않도록 기록한다 (14일 보관).
        # 안 쓴 글은 lookback_hours 동안 다음 회차 후보로 남는다.
        seen = load_json(SEEN_JSON, {})
        for i in used_ids:
            seen[i] = dt.isoformat()
        cutoff = (dt - timedelta(days=14)).isoformat()
        save_json(SEEN_JSON, {k: v for k, v in seen.items() if v >= cutoff})

    if not result["cards"]:
        print("[결과] 이번 회차는 새 기능 발표 없음")
        return

    pid = post_id(dt)
    post = {"id": pid, "date": dt.strftime("%Y-%m-%d"), "slot": slot_of(dt),
            "cover_hook": result.get("cover_hook", ""),
            "caption_intro": result["caption_intro"], "question": result["question"],
            "cards": result["cards"], "dt": dt}
    if cfg.get("video_only"):
        # 데모 영상을 확보한 카드만 중요도 순서대로 target_cards장까지 쓴다
        kept, medias, missed = [], [], []
        for c in post["cards"]:
            if len(kept) >= cfg.get("target_cards", 7):
                break
            m = prepare(c, f"{pid}-{len(kept) + 1}", video_only=True)
            if m["kind"] == "video":
                kept.append(c)
                medias.append(m)
            else:
                missed.append(c)
        # 영상 카드가 min_cards장보다 적으면 공식 글 페이지 스크롤 영상으로 채운다
        for c in missed:
            if len(kept) >= cfg.get("min_cards", 5):
                break
            m = scroll_fill(c, f"{pid}-{len(kept) + 1}")
            if m["kind"] == "video":
                kept.append(c)
                medias.append(m)
            else:
                used_ids.update(c.get("ids", []))  # 영상도 화면도 못 구한 글은 다시 시도하지 않는다
        post["cards"] = kept
        used_ids.update(i for c in kept for i in c.get("ids", []))
        mark_seen()
        if not kept:
            print("[결과] 영상이 있는 발표가 없어 이번 회차는 건너뜀")
            return
    else:
        medias = [prepare(c, f"{pid}-{i}") for i, c in enumerate(post["cards"], 1)]
        used_ids.update(i for c in post["cards"] for i in c.get("ids", []))
        mark_seen()
    print("[미디어]", [m["kind"] for m in medias])
    for old in CARDS_DIR.glob(f"{pid}-*"):
        old.unlink()
    post["images"] = render_post(post, cfg, CARDS_DIR, medias)
    # 릴스: 매 회차 하나씩 올린다. 고르는 순서는 실제 데모 영상(눈길을 끄는 것) > 화제인 소식 > 카드 순서
    if cfg.get("reels", True):
        vids = [i for i, m in enumerate(medias) if m["kind"] == "video"]
        hot_ids = {c["id"] for c in candidates if c.get("hot")}

        def reel_rank(i: int) -> tuple:
            card = post["cards"][i]
            return (1 if medias[i].get("fill") else 0,
                    0 if hot_ids & set(card.get("ids", [])) else 1, i)

        if vids:
            i = min(vids, key=reel_rank)
            reel = CARDS_DIR / f"{pid}-reel.mp4"
            if render_reel(post, cfg, post["cards"][i], medias[i]["path"], reel):
                post["reel"] = f"cards/{reel.name}"
                post["reel_card"] = i
                print("[릴스]", post["cards"][i]["product"])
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
        token, ig_id = env("IG_ACCESS_TOKEN"), env("IG_USER_ID")
        if not done.get("instagram"):
            # 이미 올라가 있으면 다시 올리지 않는다
            mid = (find_posted(build_caption(post, cfg), token, ig_id) if token and ig_id else "") \
                or post_instagram(post, cfg)
            done["instagram"] = bool(mid)
            if mid:
                done["ig_media"] = mid
                done["comment"] = False
        # 원문 댓글은 새로 올린 게시물에만 단다 (comment가 False로 남아 있으면 다음 실행에서 다시 시도)
        if done.get("instagram") and done.get("comment") is False and token and ig_id:
            mid = done.get("ig_media") or find_posted(build_caption(post, cfg), token, ig_id)
            if mid:
                done["ig_media"] = mid
                done["comment"] = comment_sources(mid, post, token)
        if done.get("instagram") and post.get("reel") and not done.get("reel"):
            mid = post_reel(post, cfg)
            done["reel"] = bool(mid)
            if mid:
                done["reel_media"] = mid
        if done.get("reel") and done.get("reel_media") and not done.get("reel_comment") and token:
            card = post["cards"][post.get("reel_card", 0)]
            done["reel_comment"] = comment_sources(done["reel_media"], {**post, "cards": [card]}, token)
        print("[게시 상태]", post["id"], done)
    save_json(STATE_JSON, state)


def rerender(pid: str) -> None:
    cfg = load_config()
    feed = load_json(FEED_JSON, {"posts": []})
    post = next((p for p in feed["posts"] if p["id"] == pid), None)
    if not post:
        print("해당 회차 없음:", pid)
        return
    y, m, d = (int(x) for x in post["date"].split("-"))
    post["dt"] = datetime(y, m, d, 8 if post["slot"] == "아침" else 18, tzinfo=KST)
    medias = [prepare(c, f"{pid}-{i}") for i, c in enumerate(post["cards"], 1)]
    print("[미디어]", [m_["kind"] for m_ in medias])
    for old in CARDS_DIR.glob(f"{pid}-*"):
        old.unlink()
    post["images"] = render_post(post, cfg, CARDS_DIR, medias)
    del post["dt"]
    feed["posts"] = [post] + [p for p in feed["posts"] if p["id"] != pid]
    save_json(FEED_JSON, feed)
    state = load_json(STATE_JSON, {})
    state.pop(pid, None)
    save_json(STATE_JSON, state)
    print(f"[다시 그림] {pid} {post['images']}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "rerender":
        rerender(sys.argv[2])
    elif cmd == "rebuild":
        rebuild(sys.argv[2])
    elif cmd == "comment":
        comment_latest(sys.argv[2])
    else:
        {"build": build, "distribute": distribute, "refresh-ig": refresh_token}[cmd]()
