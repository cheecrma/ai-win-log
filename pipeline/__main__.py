"""사용법
  python -m pipeline build        수집 → 선별 → 카드 이미지 → 사이트 데이터 갱신
  python -m pipeline preview      게시하지 않고 preview 폴더에 카드, 릴스, 캡션만 만들어 봄
  python -m pipeline distribute   최신 회차를 텔레그램, 인스타에 게시 (중복 게시 방지)
  python -m pipeline refresh-ig   인스타 장기 토큰 갱신
  python -m pipeline rerender ID  이미 만든 회차(예: 20261217-am)의 카드를 다시 그리고 다시 게시 대기로 돌림
  python -m pipeline rebuild ID   그 회차를 후보 수집부터 다시 만들고 다시 게시 대기로 돌림
"""
import sys
from datetime import datetime, timedelta

from .collect import article_text, collect
from .common import (CARDS_DIR, FEED_JSON, KST, ROOT, SEEN_JSON, STATE_JSON, current_slot, env, load_config,
                     load_json, now_kst, post_id, save_json, slot_of)
from .curate import rank_topics, write_topic
from .instagram import (build_caption, build_comment, build_reel_caption, comment_latest, comment_sources,
                        find_posted, post_instagram, post_reel, refresh_token)
from .media import prepare_videos, probe_videos, scroll_fill
from .render import render_post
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


def choose(cfg: dict, topics: list[dict], pid: str) -> tuple[dict, list, bool, dict] | None:
    """순서대로 원문을 읽고 써 보다가, 달라진 점이 분명하고 실제 시연 영상이 있는 첫 소식을 고른다.
    그런 소식이 없으면 글은 좋은데 영상만 없던 소식을 원문 화면 영상으로 대신한다.
    최근에 안 다룬 유형이 모두 탈락했을 때만 예비(최근에 다룬 유형)를 보되, 실제 시연 영상이 있어야 쓴다. (카드, 영상, 화면 녹화 여부, 소식)"""
    tries = list(enumerate(topics[: cfg.get("topic_tries", 8)]))
    main = [(n, t) for n, t in tries if not t.get("spare")]
    spare = [(n, t) for n, t in tries if t.get("spare")]
    picked = _first_usable(main, pid)
    if not picked and spare:
        print("[예비] 새 유형이 모두 탈락해 최근에 다룬 유형 중 시연 영상이 있는 소식을 찾음:", [t["product"] for _, t in spare])
        picked = _first_usable(spare, pid, need_video=True)
    return picked


def _first_usable(tries: list[tuple[int, dict]], pid: str, need_video: bool = False) -> tuple[dict, list, bool, dict] | None:
    backup = []
    for n, t in tries:
        url = next((s["url"] for s in t["srcs"] if s["type"] == "blog"), t["srcs"][0].get("page_url", ""))
        text = article_text(url)
        print("[원문]", t["product"], f"{len(text)}자", url)
        if len(text) < 600:  # 원문이 막혀 있으면 회사가 직접 쓴 요약과 영상 설명을 근거로 쓴다
            text = "\n".join([text, *(s["title"] + ". " + s["summary"] for s in t["srcs"])]).strip()
        card = write_topic(t, text)
        if not card:
            t["rejected"] = True  # 근거가 부족한 소식은 한 줄 소개에도 싣지 않는다
            continue
        clips = prepare_videos(card, f"{pid}-{n}")
        if clips:
            return card, clips, False, t
        if need_video:
            print("[제외] 예비인데 시연 영상이 없음:", t["product"])
            continue
        backup.append((card, t, n))
    for card, t, n in backup:
        clip = scroll_fill(card, f"{pid}-{n}")
        if clip:
            return card, [clip], True, t
    return None


def make_briefs(topics: list[dict], main: dict, posts: list[dict], limit: int = 3) -> list[dict]:
    """대표로 다루지 않은 소식 중 최근에 소개하지 않은 것을 한 줄씩."""
    shown = {b["url"] for p in posts[:7] for b in p.get("briefs", [])}
    out = []
    for t in topics:
        url = next((s["url"] for s in t["srcs"] if s["type"] == "blog"), t["srcs"][0]["url"])
        if t is main or t.get("rejected") or url in shown or not t.get("brief"):
            continue
        out.append({"product": t["product"], "brief": t["brief"], "source": t["srcs"][0]["source"].replace(" YouTube", ""),
                    "url": url})
    return out[:limit]


def build(at: datetime | None = None, fresh: bool = False, preview: bool = False) -> None:
    """preview=True면 preview/ 폴더에 그림과 캡션만 만들고, 기록과 게시 대기는 건드리지 않는다."""
    cfg = load_config()
    dt = at or current_slot()
    pid = post_id(dt)
    print("[회차]", pid, "(미리보기)" if preview else "")
    if not preview and load_json(STATE_JSON, {}).get(pid, {}).get("instagram"):
        print("[건너뜀] 이번 회차는 이미 인스타에 게시됨:", pid)
        return
    feed = load_json(FEED_JSON, {"meta": {}, "posts": []})
    posts = [p for p in feed["posts"] if p["id"] != pid]
    candidates = collect(cfg, ignore_seen=fresh)
    print(f"[후보] {len(candidates)}건")
    if not candidates:
        print("[결과] 새 글이 없어 이번 회차는 건너뜀")
        return
    probe_videos(candidates)
    topics = rank_topics(cfg, candidates, posts, dt)
    picked = choose(cfg, topics, pid)
    if not picked:
        print("[결과] 달라진 점이 분명한 소식이 없어 이번 회차는 건너뜀")
        return
    card, clips, whole, topic = picked
    print("[대표 소식]", card["product"], "|", card["category"], "|", card["url"], "| 원문 화면 녹화" if whole else "| 시연 영상")

    post = {"id": pid, "date": dt.strftime("%Y-%m-%d"), "slot": slot_of(dt), "category": card["category"],
            "cover_hook": card["cover_hook"], "question": card["question"], "cards": [card],
            "briefs": make_briefs(topics, topic, posts), "dt": dt}
    out_dir = ROOT / "preview" if preview else CARDS_DIR
    for old in out_dir.glob(f"{pid}-*"):
        old.unlink()
    post["images"] = render_post(post, cfg, out_dir, clips, whole)
    del post["dt"]
    if preview:
        (out_dir / "caption.txt").write_text(
            "[캐러셀]\n" + build_caption(post, cfg) + "\n\n[릴스]\n" + build_reel_caption(post, cfg, card)
            + "\n\n[댓글]\n" + build_comment(post), encoding="utf-8")
        print("[미리보기] preview 폴더에 저장, 게시하지 않음")
        return

    # 대표로 쓴 글만 다시 보지 않도록 기록한다 (14일 보관)
    seen = load_json(SEEN_JSON, {})
    seen.update({i: dt.isoformat() for i in card["ids"]})
    cutoff = (dt - timedelta(days=14)).isoformat()
    save_json(SEEN_JSON, {k: v for k, v in seen.items() if v >= cutoff})
    feed["meta"] = {k: cfg.get(k, "") for k in ("brand", "tagline", "instagram_handle", "telegram_channel_url")}
    feed["posts"] = [post] + posts
    save_json(FEED_JSON, feed)
    print(f"[결과] {pid} 슬라이드 {len(post['images'])}장 생성")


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
        if not post["cards"][0].get("before"):
            continue  # 예전 형식 회차는 다시 건드리지 않는다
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
    if not post or not post["cards"][0].get("before"):
        print("다시 그릴 수 없음 (회차가 없거나 예전 형식):", pid)
        return
    card = post["cards"][0]
    clips = prepare_videos(card, pid)
    whole = not clips
    if whole:
        clip = scroll_fill(card, pid)
        clips = [clip] if clip else []
    if not clips:
        print("[중단] 영상을 다시 받지 못해 기존 카드를 그대로 둠:", pid)
        return
    post["dt"] = _slot_time(pid)
    for old in CARDS_DIR.glob(f"{pid}-*"):
        old.unlink()
    post["images"] = render_post(post, cfg, CARDS_DIR, clips, whole)
    del post["dt"]
    save_json(FEED_JSON, feed)
    state = load_json(STATE_JSON, {})
    state.pop(pid, None)
    save_json(STATE_JSON, state)
    print(f"[다시 그림] {pid} {post['images']}")


def test_collect() -> None:
    """수집과 순위만 확인한다. 게시하지 않는다."""
    cfg = load_config()
    found = collect(cfg)
    probe_videos(found)
    for c in found:
        print("[후보]", c["source"], "|", c["title"][:60], "| 영상" if c.get("videos") else "")
    rank_topics(cfg, found, load_json(FEED_JSON, {"posts": []})["posts"], current_slot())


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "rerender":
        rerender(sys.argv[2])
    elif cmd == "rebuild":
        rebuild(sys.argv[2])
    elif cmd == "comment":
        comment_latest(sys.argv[2])
    else:
        {"build": build, "preview": lambda: build(preview=True), "test-collect": test_collect, "distribute": distribute, "refresh-ig": refresh_token}[cmd]()
