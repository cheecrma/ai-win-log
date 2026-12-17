"""인스타그램 캐러셀 게시 (Instagram API with Instagram Login).
이미지는 공개 URL이어야 하므로 GitHub Pages에 배포된 뒤 실행한다."""
import time

import requests

from .common import env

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


def build_caption(post: dict, cfg: dict) -> str:
    from .common import WEEKDAYS_KO
    y, m, d = (int(x) for x in post["date"].split("-"))
    import datetime as _dt
    wd = WEEKDAYS_KO[_dt.date(y, m, d).weekday()]
    ampm = "오전" if post["slot"] == "아침" else "오후"
    lines = [f"{y}년 {m}월 {d}일 {wd}요일 {ampm} 정리", ""]
    if post.get("caption_intro"):
        lines += [post["caption_intro"], ""]
    for i, c in enumerate(post["cards"], 1):
        lines.append(f"{i}. {c['product']}: {c['headline']}")
    if post.get("question"):
        lines += ["", post["question"]]
    srcs = list(dict.fromkeys(c.get("source", "") for c in post["cards"] if c.get("source")))
    site = cfg.get("site_url", "").replace("https://", "").rstrip("/")
    lines += ["", "출처: " + ", ".join(srcs) + " 공식 발표",
              f"원문 링크와 데모 영상 모음: {site} (프로필 링크)", "", " ".join(cfg.get("hashtags", []))]
    return "\n".join(lines)[:2100]


def post_instagram(post: dict, cfg: dict) -> bool:
    token, ig_id = env("IG_ACCESS_TOKEN"), env("IG_USER_ID")
    if not token or not ig_id:
        print("[인스타] 토큰 또는 계정 ID가 없어 건너뜀")
        return False

    base = cfg["site_url"].rstrip("/") + "/"
    urls = [base + rel for rel in post["images"][:10]]
    if not _wait_public(urls[-1]):
        print("[인스타] 이미지가 아직 공개되지 않음:", urls[-1])
        return False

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
            return False
        cid = r.json()["id"]
        if u.endswith(".mp4") and not _wait_container(cid, token, minutes=8):
            return False  # 영상은 인스타 쪽 처리가 끝나야 캐러셀에 넣을 수 있다
        children.append(cid)

    data = {"media_type": "CAROUSEL", "children": ",".join(children),
            "caption": build_caption(post, cfg), "access_token": token}
    if cfg.get("instagram_ai_label"):
        data["is_ai_generated"] = "true"
    r = requests.post(f"{GRAPH}/{ig_id}/media", data=data, timeout=60)
    if not r.ok:
        print("[인스타] 캐러셀 컨테이너 실패:", r.text)
        return False
    cid = r.json()["id"]
    if not _wait_container(cid, token):
        return False

    r = requests.post(f"{GRAPH}/{ig_id}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=60)
    print("[인스타] 게시 결과:", r.status_code, r.text)
    return r.ok


def refresh_token() -> None:
    """장기 토큰(60일) 갱신. 한 달에 한 번 수동 실행 후 새 토큰을 Secrets에 넣는다."""
    r = requests.get("https://graph.instagram.com/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": env("IG_ACCESS_TOKEN")}, timeout=20)
    print(r.json())
