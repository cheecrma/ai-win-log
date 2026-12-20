"""화제성 신호: 지금 사람들이 몰리는 AI를 공식 무료 API로 잡는다.
- Hacker News (Algolia 검색 API): 최근 72시간 점수 높은 AI 글
- Hugging Face (공식 API): 인기 데모(Spaces), 인기 모델
소셜 영상은 가져오지 않는다. 여기서 얻는 건 '무엇이 화제인지'와 공식 페이지 주소뿐이다."""
import hashlib
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests

UA = {"User-Agent": "Mozilla/5.0 (ai-trend-feed bot; +https://github.com)"}
AI_RE = re.compile(r"\b(AI|A\.I\.|LLMs?|GPT[\w.-]*|ChatGPT|Claude|Gemini|Gemma|Llama|Qwen|Mistral|DeepSeek|Grok|OpenAI|"
                   r"Anthropic|DeepMind|agents?|agentic|models?|diffusion|Sora|Veo|neural|transformers?|robots?|"
                   r"robotics|text-to-[a-z]+|voice|speech)\b", re.I)

# 화제 글 중 후보로 바로 넣을 공식 도메인 (회사 공식 발표만)
OFFICIAL = {
    "openai.com": "OpenAI", "anthropic.com": "Anthropic", "deepmind.google": "Google DeepMind",
    "blog.google": "Google AI", "research.google": "Google AI", "ai.meta.com": "Meta AI",
    "mistral.ai": "Mistral AI", "x.ai": "xAI", "huggingface.co": "Hugging Face", "nvidia.com": "NVIDIA",
    "github.blog": "GitHub", "qwenlm.github.io": "Qwen", "deepseek.com": "DeepSeek",
    "runwayml.com": "Runway", "runway.com": "Runway", "lumalabs.ai": "Luma AI", "bfl.ai": "Black Forest Labs",
    "elevenlabs.io": "ElevenLabs", "stability.ai": "Stability AI", "machinelearning.apple.com": "Apple",
    "microsoft.com": "Microsoft AI", "suno.com": "Suno", "cohere.com": "Cohere", "perplexity.ai": "Perplexity",
}
# 얼굴 바꾸기, 성인용처럼 소개하지 않을 데모
BAD_RE = re.compile(r"face[\s_-]?swap|deepfake|nsfw|uncensored|undress|nude|porn|hentai", re.I)


def _id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def _host(url: str) -> str:
    h = urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def _official_name(url: str) -> str:
    h = _host(url)
    for dom, name in OFFICIAL.items():
        if h == dom or h.endswith("." + dom):
            return name
    return ""


def _norm(url: str) -> str:
    p = urlparse(url)
    return (_host(url) + p.path).rstrip("/").lower()


def hn_hot(hours: int = 72, min_points: int = 80) -> list[dict]:
    since = int(time.time()) - hours * 3600
    url = ("https://hn.algolia.com/api/v1/search?tags=story&hitsPerPage=100"
           f"&numericFilters=created_at_i>{since},points>{min_points}")
    try:
        hits = requests.get(url, headers=UA, timeout=20).json().get("hits", [])
    except (requests.RequestException, ValueError) as e:
        print("[화제 수집 실패] Hacker News", e)
        return []
    out = [{"title": h.get("title") or "", "url": h.get("url") or "", "points": h.get("points") or 0,
            "comments": h.get("num_comments") or 0, "time": h.get("created_at_i") or 0}
           for h in hits if h.get("url") and AI_RE.search(h.get("title") or "")]
    out.sort(key=lambda x: x["points"], reverse=True)
    return out


# 눈으로 보이는 결과를 만드는 모델 (모델 소개 페이지에 시연 영상이 붙어 있는 경우가 많다)
VISUAL_TASKS = ("text-to-video", "image-to-video", "video-to-video", "text-to-image", "image-to-image",
                "image-to-3d", "text-to-3d", "text-to-speech", "text-to-audio", "any-to-any", "robotics")


def hf_trending(kind: str, limit: int = 20, max_age_days: int = 30, task: str = "") -> list[dict]:
    url = (f"https://huggingface.co/api/{kind}?sort=trendingScore&limit={limit}"
           + ("&full=true" if kind == "spaces" else "") + (f"&pipeline_tag={task}" if task else ""))
    try:
        rows = requests.get(url, headers=UA, timeout=20).json()
    except (requests.RequestException, ValueError) as e:
        print("[화제 수집 실패] Hugging Face", kind, e)
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    out = []
    for rank, r in enumerate(rows, 1):
        rid = r.get("id", "")
        card = r.get("cardData") or {}
        try:
            created = datetime.fromisoformat(str(r.get("createdAt", "")).replace("Z", "+00:00"))
        except ValueError:
            continue
        text = " ".join([rid, str(card.get("title", "")), str(card.get("short_description", ""))])
        if created < cutoff or BAD_RE.search(text):
            continue
        out.append({"id": rid, "rank": rank, "likes": r.get("likes", 0), "created": created.isoformat(),
                    "title": card.get("title") or rid.split("/")[-1], "short": card.get("short_description", ""),
                    "pipeline": r.get("pipeline_tag", "")})
    return out


def apply_trends(items: list[dict], seen: dict) -> tuple[list[dict], dict]:
    """기존 후보에 화제 표시(hot)를 달고, 화제인 공식 발표와 인기 데모를 새 후보로 돌려준다."""
    hn = hn_hot()
    spaces = hf_trending("spaces")
    models = hf_trending("models", limit=25, max_age_days=21)
    visual = {m["id"]: m for m in models if m["pipeline"] in VISUAL_TASKS}
    for task in ("text-to-video", "image-to-video"):
        for m in hf_trending("models", limit=8, max_age_days=30, task=task):
            visual.setdefault(m["id"], m)
    print(f"[화제] Hacker News {len(hn)}건, Hugging Face 데모 {len(spaces)}건, 모델 {len(models)}건, "
          f"영상, 이미지 생성 모델 {len(visual)}건")

    by_url = {_norm(h["url"]): h for h in hn}
    for it in items:
        h = by_url.get(_norm(it["url"]))
        if h:
            it["hot"] = f"Hacker News {h['points']}점, 댓글 {h['comments']}개"

    have = {_norm(it["url"]) for it in items}
    extra = []
    for h in hn:
        name = _official_name(h["url"])
        if not name or _norm(h["url"]) in have or _id(h["url"]) in seen:
            continue
        extra.append({
            "id": _id(h["url"]), "source": name, "type": "blog", "title": h["title"][:200], "url": h["url"],
            "published": datetime.fromtimestamp(h["time"], tz=timezone.utc).isoformat(),
            "summary": f"개발자 커뮤니티 Hacker News에서 {h['points']}점을 받은 공식 발표.",
            "image": "", "youtube_id": "", "video_file_url": "", "page_url": "",
            "hot": f"Hacker News {h['points']}점, 댓글 {h['comments']}개",
        })
    for s in spaces[:10]:
        url = f"https://huggingface.co/spaces/{s['id']}"
        if _id(url) in seen:
            continue
        extra.append({
            "id": _id(url), "source": s["id"].split("/")[0], "type": "blog", "title": s["title"], "url": url,
            "published": s["created"],
            "summary": (s["short"] or "") + f" (Hugging Face에서 지금 바로 써볼 수 있는 데모, 인기 {s['rank']}위, 좋아요 {s['likes']})",
            "image": "", "youtube_id": "", "video_file_url": "", "page_url": "",
            "hot": f"Hugging Face 인기 데모 {s['rank']}위",
        })
    for m in list(visual.values())[:10]:
        url = f"https://huggingface.co/{m['id']}"
        if _id(url) in seen or _norm(url) in have:
            continue
        extra.append({
            "id": _id(url), "source": m["id"].split("/")[0], "type": "blog", "title": m["id"].split("/")[-1],
            "url": url, "published": m["created"],
            "summary": f"Hugging Face에서 지금 인기인 새 {m['pipeline']} 모델 (좋아요 {m['likes']}). 공개된 오픈 모델.",
            "image": "", "youtube_id": "", "video_file_url": "", "page_url": "",
            "hot": f"Hugging Face 인기 {m['pipeline']} 모델",
        })
    signals = {
        "hn": [f"{h['title']} ({h['points']}점)" for h in hn[:15]],
        "hf_models": [f"{m['id']} ({m['pipeline'] or '모델'}, 인기 {m['rank']}위)" for m in models[:10]],
    }
    return extra, signals
