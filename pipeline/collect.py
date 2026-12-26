"""1단계 수집: 공식 블로그 RSS와 공식 YouTube 채널 RSS에서 새 글만 모은다."""
import calendar
import hashlib
import html
import re
import time
from datetime import datetime, timedelta, timezone

import feedparser
import requests

from .common import SEEN_JSON, load_json, now_kst
from .sources import allowed, official_name

UA = {"User-Agent": "Mozilla/5.0 (ai-trend-feed bot; +https://github.com)"}
YT_ID_RE = re.compile(r"(?:youtube\.com/(?:embed/|watch\?v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})")
OG_IMAGE_RE = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', re.I)
OG_IMAGE_RE2 = re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', re.I)
OG_VIDEO_RE = re.compile(r'<meta[^>]+property=["\']og:video(?::url|:secure_url)?["\'][^>]+content=["\']([^"\']+\.mp4[^"\']*)', re.I)
MP4_RE = re.compile(r'(?:src|href)=["\'](https://[^"\']+?\.mp4)(?:\?[^"\']*)?["\']', re.I)
TAG_RE = re.compile(r"<[^>]+>")
URL_RE = re.compile(r"https?://[^\s<>\"')]+")
SOCIAL_RE = re.compile(r"(youtube\.com|youtu\.be|twitter\.com|//x\.com|instagram\.com|linkedin\.com|"
                       r"facebook\.com|tiktok\.com|discord\.(?:gg|com)|threads\.net|reddit\.com)", re.I)


def _official_link(desc: str) -> str:
    """유튜브 영상 설명에서 공식 발표 글 링크(소셜 링크 제외)를 찾는다."""
    for u in URL_RE.findall(desc or ""):
        u = u.rstrip(".,;")
        if not SOCIAL_RE.search(u):
            return u
    return ""


def _clean(text: str, limit: int = 1200) -> str:
    text = html.unescape(TAG_RE.sub(" ", text or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _entry_time(entry) -> datetime | None:
    if entry.get("_ts"):
        return entry["_ts"]
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    return None


def _item_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def _enrich_from_page(url: str) -> dict:
    """원문 페이지에서 대표 이미지(og:image)와 YouTube 영상 ID를 찾는다."""
    out = {"image": "", "youtube_id": "", "video_file_url": ""}
    try:
        r = requests.get(url, headers=UA, timeout=12)
        if r.ok:
            page = r.text
            m = OG_IMAGE_RE.search(page) or OG_IMAGE_RE2.search(page)
            if m:
                out["image"] = html.unescape(m.group(1))
            v = OG_VIDEO_RE.search(page) or MP4_RE.search(page)
            if v:
                out["video_file_url"] = html.unescape(v.group(1))
            y = YT_ID_RE.search(page)
            if y:
                out["youtube_id"] = y.group(1)
    except requests.RequestException:
        pass
    return out


PAGE_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def _meta(page: str, prop: str) -> str:
    for pat in (rf'<meta[^>]+(?:property|name)=["\']{prop}["\'][^>]+content=["\']([^"\']+)',
                rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{prop}["\']'):
        m = re.search(pat, page, re.I)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


def _page_time(page: str) -> datetime | None:
    """글 페이지에서 게시일을 찾는다. 메타 태그, 구조화 데이터, time 태그, 본문 날짜 순."""
    raw = (_meta(page, "article:published_time")
           or (re.search(r'"datePublished"\s*:\s*"([^"]+)"', page) or [None, ""])[1]
           or (re.search(r'<time[^>]+datetime=["\']([^"\']+)', page, re.I) or [None, ""])[1]
           or (re.search(r'"date"\s*:\s*"(20\d\d-\d\d-\d\dT[^"]+)"', page) or [None, ""])[1])
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    m = re.search(rf"({MONTHS}) (\d{{1,2}}), (20\d\d)", TAG_RE.sub(" ", page))
    if m:
        return datetime.strptime(" ".join(m.groups()), "%B %d %Y").replace(tzinfo=timezone.utc)
    m = re.search(r"(20\d\d)\s?[.\-/년]\s?(\d{1,2})\s?[.\-/월]\s?(\d{1,2})", TAG_RE.sub(" ", page))
    if m:  # 한국식 날짜 (2026.12.17, 2026년 12월 17일)
        try:
            return datetime(*map(int, m.groups()), tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _get_html(url: str) -> str:
    """일반 요청으로 페이지를 가져오고, 막히면 실제 브라우저(Playwright)로 다시 연다."""
    headers = {**PAGE_UA, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9"}
    try:
        r = requests.get(url, headers=headers, timeout=15)
        if r.ok:
            return r.text
    except requests.RequestException:
        pass
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(user_agent=PAGE_UA["User-Agent"])
            pg.goto(url, wait_until="domcontentloaded", timeout=45_000)
            pg.wait_for_timeout(2000)
            page = pg.content()
            b.close()
        return page
    except Exception as e:  # 브라우저로도 안 되면 건너뛴다
        print("[수집 실패]", url, e)
        return ""


DROP_RE = re.compile(r"<(script|style|noscript|svg|nav|header|footer|form|aside)\b.*?</\1>", re.I | re.S)
BLOCKED_RE = re.compile(r"just a moment|verify you are human|access denied|enable javascript and cookies", re.I)


def article_text(url: str, limit: int = 12000) -> str:
    """원문 본문. 요약만 보고 쓰면 설명이 얇아지므로, 글을 쓰기 직전에 본문을 읽는다."""
    if not url or "youtube.com" in url or "youtu.be" in url:
        return ""
    page = _get_html(url)
    if not page:
        return ""
    page = DROP_RE.sub(" ", page)
    best = ""
    for tag in ("article", "main"):
        for m in re.finditer(rf"<{tag}\b.*?</{tag}>", page, re.I | re.S):
            t = _clean(m.group(0), limit)
            best = t if len(t) > len(best) else best
    text = best if len(best) >= 600 else _clean(page, limit)
    return "" if len(text) < 1500 and BLOCKED_RE.search(text) else text


def _page_entries(feed: dict, seen: dict, limit: int = 12) -> list[dict]:
    """RSS가 없는 공식 뉴스 목록 페이지에서 글 주소를 뽑고, 글마다 제목, 요약, 게시일을 읽는다."""
    from urllib.parse import urljoin, urlparse
    listing = _get_html(feed["url"])
    if not listing:
        return []
    pat = re.compile(feed["pattern"])
    links: list[str] = []
    for m in re.finditer(r'href=["\']([^"\']+)["\']', listing):
        u = urljoin(feed["url"], html.unescape(m.group(1))).split("#")[0].split("?")[0]
        if pat.search(urlparse(u).path) and u not in links:
            links.append(u)
    out = []
    for u in links[:limit]:
        if _item_id(u) in seen:
            continue
        page = _get_html(u)
        ts = _page_time(page) if page else None
        if not ts:
            continue  # 게시일을 모르는 페이지(분류 목록 등)는 건너뛴다
        out.append({"link": u, "title": _meta(page, "og:title"),
                    "summary": _meta(page, "og:description"), "_ts": ts})
    return out


def collect(cfg: dict, ignore_seen: bool = False) -> list[dict]:
    seen = {} if ignore_seen else load_json(SEEN_JSON, {})
    since = now_kst() - timedelta(hours=cfg.get("lookback_hours", 36))
    items: list[dict] = []

    for feed in cfg["feeds"]:
        if feed["type"] == "page":
            entries = _page_entries(feed, seen)
        else:
            try:
                resp = requests.get(feed["url"], headers=UA, timeout=15)
                if resp.status_code >= 500:  # 잠깐 바쁜 서버는 한 번 더
                    time.sleep(5)
                    resp = requests.get(feed["url"], headers=UA, timeout=15)
                resp.raise_for_status()
                entries = feedparser.parse(resp.content).entries
            except requests.RequestException as e:
                print(f"[수집 실패] {feed['name']}: {e}")
                continue

        count = 0
        for e in entries:
            url = e.get("link", "")
            if not url:
                continue
            iid = _item_id(url)
            ts = _entry_time(e)
            if iid in seen or (ts and ts < since):
                continue

            item = {
                "id": iid,
                "source": feed["name"],
                "type": "blog" if feed["type"] == "page" else feed["type"],
                "title": _clean(e.get("title", ""), 200),
                "url": url,
                "published": ts.isoformat() if ts else "",
                "summary": _clean(e.get("summary", "") or e.get("description", "")),
                "image": "",
                "youtube_id": "",
                "video_file_url": "",
                "page_url": "",
            }
            if feed["type"] == "youtube":
                vid = e.get("yt_videoid") or (YT_ID_RE.search(url).group(1) if YT_ID_RE.search(url) else "")
                item["youtube_id"] = vid
                item["image"] = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else ""
                desc = e.get("media_description") or ""
                item["summary"] = _clean(desc) or item["summary"]
                item["page_url"] = _official_link(desc)
            if not allowed(item):
                continue  # 허깅페이스 개인 글, 성인용 등
            if "huggingface.co" in url:
                item["source"] = official_name(url)
            items.append(item)
            count += 1
        print(f"[수집] {feed['name']}: 새 글 {count}건")

    items.sort(key=lambda x: x["published"], reverse=True)
    # 화제성 신호: 기존 후보에 화제 표시를 달고, 화제인 공식 발표와 인기 데모를 후보에 더한다
    extra, signals = [], {}
    if cfg.get("trends", True):
        try:
            from .trends import apply_trends
            extra, signals = apply_trends(items, seen)
        except Exception as e:  # 화제 수집이 실패해도 평소 수집은 그대로 진행
            print("[화제 수집 실패]", e)
    cfg["_signals"] = signals
    hot_first = sorted(items, key=lambda x: (not x.get("hot"), ""))  # 화제 표시된 후보는 잘리지 않게 앞으로
    keep = hot_first[: max(0, cfg.get("max_candidates", 40) - len(extra))]
    items = sorted(keep, key=lambda x: x["published"], reverse=True) + extra

    # 블로그 글은 원문에서 대표 이미지와 데모 영상을 찾아 붙인다
    for it in items:
        if it["type"] == "blog":
            it.update({k: v for k, v in _enrich_from_page(it["url"]).items() if v})
        elif it["type"] == "youtube" and it.get("page_url"):
            # 유튜브 영상은 내려받지 않으므로, 설명 속 공식 글에서 데모 영상 파일을 찾는다
            found = _enrich_from_page(it["page_url"])
            if found.get("video_file_url"):
                it["video_file_url"] = found["video_file_url"]
    return items
