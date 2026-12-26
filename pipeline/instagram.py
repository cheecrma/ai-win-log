"""인스타그램 캐러셀 게시 (Instagram API with Instagram Login).
이미지는 공개 URL이어야 하므로 GitHub Pages에 배포된 뒤 실행한다."""
import re
import time

import requests

from .common import env
from .sources import source_label

GRAPH = "https://graph.facebook.com/v25.0" if env("IG_ACCESS_TOKEN").startswith("EAA") else "https://graph.instagram.com/v25.0"


def _wait_public(url: str, minutes: int = 10) -> bool:
    end = time.time() + minutes * 60
    while time.time() < end:
        try:
            if requests.head(url, timeout=10).status_code == 200:
                return True
        except requests.RequestException:
            pass
        time.sleep(15)
    return False


def _wait_container(cid: str, token: str, minutes: int = 5) -> bool:
    end = time.time() + minutes * 60
    while time.time() < end:
        r = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code", "access_token": token}, timeout=20)
        status = r.json().get("status_code")
        if status == "FINISHED":
            return True
        if status in ("ERROR", "EXPIRED"):
            print("[인스타] 컨테이너 오류:", r.text)
            return False
        time.sleep(5)
    return False


def find_posted(caption: str, token: str, ig_id: str) -> str:
    """같은 캡션 첫 줄로 이미 올라간 게시물이 있으면 그 ID를 돌려준다 (게시 응답이 오류여도 실제로는 올라간 경우 대비)."""
    first = caption.strip().split("\n")[0].strip()
    try:
        r = requests.get(f"{GRAPH}/{ig_id}/media", params={"fields": "id,caption", "limit": 10, "access_token": token},
                         timeout=30)
        for m in r.json().get("data", []) if r.ok else []:
            if (m.get("caption") or "").strip().split("\n")[0].strip() == first:
                return m["id"]
    except (requests.RequestException, ValueError):
        pass
    return ""


def _one_line(t) -> str:
    return re.sub(r"\s*\n\s*", " ", str(t or "")).strip()


def hashtags(card: dict, cfg: dict) -> str:
    """인스타는 게시물당 해시태그를 5개로 제한한다. 넓은 태그보다 이 소식에 맞는 태그를 앞에 둔다."""
    from .curate import CATEGORIES
    tags = []
    for t in [card.get("company_tag", ""), CATEGORIES.get(card.get("category", ""), ""), *cfg.get("hashtags", [])]:
        t = "#" + re.sub(r"[^0-9A-Za-z가-힣_]", "", t)
        if len(t) > 1 and t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    return " ".join(tags[: min(5, cfg.get("max_hashtags", 5))])


def _story(card: dict) -> list[str]:
    lines = [f"전에는: {_one_line(card['before'])}", f"이제는: {_one_line(card['after'])}"]
    if card.get("number"):
        lines.append(f"숫자로 보면: {card['number']['value']}, {_one_line(card['number']['label'])}")
    if card.get("notable"):
        lines += ["", _one_line(card["notable"])]
    if card.get("access"):
        lines.append(f"지금 볼 수 있는 곳: {_one_line(card['access'])}")
    return lines


def build_caption(post: dict, cfg: dict) -> str:
    """캐러셀 캡션. 첫 줄은 중복 게시 확인(find_posted)에도 쓰이므로 날짜를 넣어 릴스, 다른 날과 구분한다."""
    card = post["cards"][0]
    _, m, d = (int(x) for x in post["date"].split("-"))
    lines = [f"{card['cover_hook']} ({m}.{d})", "", _one_line(card["body"]), "", *_story(card)]
    if post.get("briefs"):
        lines += ["", "오늘 나온 다른 소식"] + [f"- {b['product']}: {b['brief']}" for b in post["briefs"]]
    if card.get("question"):
        lines += ["", f"💬 {_one_line(card['question'])}"]
    lines += ["", "궁금해할 친구에게 보내주세요. 매일 아침 새 AI 하나, @" + cfg.get("instagram_handle", ""),
              f"출처: {source_label(card)}, 원문 링크는 댓글에", "", hashtags(card, cfg)]
    return "\n".join(lines)[:2100]


def post_instagram(post: dict, cfg: dict) -> str:
    """캐러셀을 올리고 게시물 ID를 돌려준다 (실패하면 빈 문자열)."""
    token, ig_id = env("IG_ACCESS_TOKEN"), env("IG_USER_ID")
    if not token or not ig_id:
        print("[인스타] 토큰 또는 계정 ID가 없어 건너뜀")
        return ""

    base = cfg["site_url"].rstrip("/") + "/"
    urls = [base + rel for rel in post["images"][:10]]
    if not _wait_public(urls[-1]):
        print("[인스타] 이미지가 아직 공개되지 않음:", urls[-1])
        return ""

    children = []
    for u in urls:
        data = {"is_carousel_item": "true", "access_token": token}
        if u.endswith(".mp4"):
            data.update({"media_type": "VIDEO", "video_url": u})
        else:
            data["image_url"] = u
        r = requests.post(f"{GRAPH}/{ig_id}/media", data=data, timeout=60)
        if not r.ok:
            print("[인스타] 슬라이드 컨테이너 실패:", u, r.text)
            return ""
        cid = r.json()["id"]
        if u.endswith(".mp4") and not _wait_container(cid, token, minutes=8):
            return ""  # 영상은 인스타 쪽 처리가 끝나야 캐러셀에 넣을 수 있다
        children.append(cid)

    data = {"media_type": "CAROUSEL", "children": ",".join(children),
            "caption": build_caption(post, cfg), "access_token": token}
    if cfg.get("instagram_ai_label"):
        data["is_ai_generated"] = "true"
    r = requests.post(f"{GRAPH}/{ig_id}/media", data=data, timeout=60)
    if not r.ok:
        print("[인스타] 캐러셀 컨테이너 실패:", r.text)
        return ""
    cid = r.json()["id"]
    if not _wait_container(cid, token):
        return ""

    r = requests.post(f"{GRAPH}/{ig_id}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=60)
    print("[인스타] 게시 결과:", r.status_code, r.text)
    if r.ok:
        return r.json().get("id", "")
    time.sleep(20)  # 오류 응답이어도 실제로는 올라간 경우가 있다
    mid = find_posted(data["caption"], token, ig_id)
    if mid:
        print("[인스타] 오류 응답이었지만 실제로 게시됨:", mid)
    return mid


def build_reel_caption(post: dict, cfg: dict, card: dict) -> str:
    lines = [f"{card['cover_hook']} 🎬", "", *_story(card)]
    if card.get("question"):
        lines += ["", f"💬 {_one_line(card['question'])}"]
    lines += ["", "어떻게 되는 건지는 프로필의 오늘 게시물에 풀어뒀어요. @" + cfg.get("instagram_handle", ""),
              f"출처: {source_label(card)}, 원문 링크는 댓글에", "", hashtags(card, cfg)]
    return "\n".join(lines)[:2100]


def post_reel(post: dict, cfg: dict) -> str:
    """대표 소식 하나를 릴스로 올린다. 릴스는 팔로우하지 않은 사람에게도 추천돼 새 사람에게 닿는 통로다."""
    token, ig_id = env("IG_ACCESS_TOKEN"), env("IG_USER_ID")
    if not token or not ig_id or not post.get("reel"):
        return ""
    url = cfg["site_url"].rstrip("/") + "/" + post["reel"]
    if not _wait_public(url):
        print("[릴스] 영상이 아직 공개되지 않음:", url)
        return ""
    card = post["cards"][post.get("reel_card", 0)]
    data = {"media_type": "REELS", "video_url": url, "caption": build_reel_caption(post, cfg, card),
            "share_to_feed": "false", "access_token": token}
    r = requests.post(f"{GRAPH}/{ig_id}/media", data=data, timeout=60)
    if not r.ok:
        print("[릴스] 컨테이너 실패:", r.text)
        return ""
    cid = r.json()["id"]
    if not _wait_container(cid, token, minutes=10):
        return ""
    r = requests.post(f"{GRAPH}/{ig_id}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=60)
    print("[릴스] 게시 결과:", r.status_code, r.text)
    if r.ok:
        return r.json().get("id", "")
    time.sleep(20)
    mid = find_posted(data["caption"], token, ig_id)
    if mid:
        print("[릴스] 오류 응답이었지만 실제로 게시됨:", mid)
    return mid


def build_comment(post: dict) -> str:
    """카드별 제목, 출처, 원문 주소를 댓글 한 개로 정리한다. 인스타는 링크를 눌러 열 수 없어 주소를 짧게 쓴다."""
    lines = ["📎 오늘 소개한 내용 원문"]
    for i, c in enumerate(post["cards"] + (post.get("briefs") or []), 1):
        lines.append(f"{i}. {c['product']} ({source_label(c)})")
        url = c.get("url", "").replace("https://", "").replace("http://", "").removeprefix("www.").rstrip("/")
        if url:
            lines.append(url)
    return "\n".join(lines)[:2100]


def comment_sources(media_id: str, post: dict, token: str) -> bool:
    """게시물에 원문 링크 댓글을 단다. 댓글이 실패해도 게시물은 그대로 둔다."""
    if not media_id:
        return False
    r = requests.post(f"{GRAPH}/{media_id}/comments",
                      data={"message": build_comment(post), "access_token": token}, timeout=60)
    print("[인스타] 원문 댓글:", r.status_code, r.text[:300])
    return r.ok


def comment_latest(pid: str) -> None:
    """이미 올라간 회차(가장 최근 게시물)에 원문 댓글만 단다."""
    from .common import FEED_JSON, load_json
    token, ig_id = env("IG_ACCESS_TOKEN"), env("IG_USER_ID")
    post = next((p for p in load_json(FEED_JSON, {"posts": []})["posts"] if p["id"] == pid), None)
    if not post or not token or not ig_id:
        print("[인스타] 회차나 토큰이 없음:", pid)
        return
    r = requests.get(f"{GRAPH}/{ig_id}/media", params={"fields": "id,timestamp", "limit": 1, "access_token": token}, timeout=30)
    print("[인스타] 최근 게시물:", r.status_code, r.text[:200])
    items = r.json().get("data", []) if r.ok else []
    if items:
        comment_sources(items[0]["id"], post, token)


def refresh_token() -> None:
    """장기 토큰(60일) 갱신. 한 달에 한 번 수동 실행 후 새 토큰을 Secrets에 넣는다."""
    r = requests.get("https://graph.instagram.com/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": env("IG_ACCESS_TOKEN")}, timeout=20)
    print(r.json())
