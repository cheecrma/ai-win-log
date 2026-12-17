"""1단계 수집: 공식 블로그 RSS와 공식 YouTube 채널 RSS에서 새 글만 모은다."""
import calendar
import hashlib
import html
import re
from datetime import datetime, timedelta, timezone

import feedparser
import requests

from .common import SEEN_JSON, load_json, now_kst

UA = {"User-Agent": "Mozilla/5.0 (ai-trend-feed bot; +https://github.com)"}
YT_ID_RE = re.compile(r"(?:youtube\.com/(?:embed/|watch\?v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})")
OG_IMAGE_RE = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', re.I)
OG_IMAGE_RE2 = re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', re.I)
OG_VIDEO_RE = re.compile(r'<meta[^>]+property=["\']og:video(?::url|:secure_url)?["\'][^>]+content=["\']([^"\']+\.mp4[^"\']*)', re.I)
MP4_RE = re.compile(r'(?:src|href)=["\'](https://[^"\']+?\.mp4)(?:\?[^"\']*)?["\']', re.I)
TAG_RE = re.compile(r"<[^>]+>")


def _clean(text: str, limit: int = 1200) -> str:
    text = html.unescape(TAG_RE.sub(" ", text or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _entry_time(entry) -> datetime | None:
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


def collect(cfg: dict, ignore_seen: bool = False) -> list[dict]:
    seen = {} if ignore_seen else load_json(SEEN_JSON, {})
    since = now_kst() - timedelta(hours=cfg.get("lookback_hours", 36))
    items: list[dict] = []

    for feed in cfg["feeds"]:
        try:
            resp = requests.get(feed["url"], headers=UA, timeout=15)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except requests.RequestException as e:
            print(f"[수집 실패] {feed['name']}: {e}")
            continue

        count = 0
        for e in parsed.entries:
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
                "type": feed["type"],
                "title": _clean(e.get("title", ""), 200),
                "url": url,
                "published": ts.isoformat() if ts else "",
                "summary": _clean(e.get("summary", "") or e.get("description", "")),
                "image": "",
                "youtube_id": "",
                "video_file_url": "",
            }
            if feed["type"] == "youtube":
                vid = e.get("yt_videoid") or (YT_ID_RE.search(url).group(1) if YT_ID_RE.search(url) else "")
                item["youtube_id"] = vid
                item["image"] = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else ""
                desc = e.get("media_description") or ""
                item["summary"] = _clean(desc) or item["summary"]
            items.append(item)
            count += 1
        print(f"[수집] {feed['name']}: 새 글 {count}건")

    items.sort(key=lambda x: x["published"], reverse=True)
    items = items[: cfg.get("max_candidates", 40)]

    # 블로그 글은 원문에서 대표 이미지와 데모 영상을 찾아 붙인다
    for it in items:
        if it["type"] == "blog":
            it.update({k: v for k, v in _enrich_from_page(it["url"]).items() if v})
    return items
