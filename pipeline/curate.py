"""2단계 선별, 작성. 하루에 소식 하나를 깊게 다룬다.
1) rank_topics: 후보에서 오늘 다룰 만한 소식을 순서대로 고른다 (최근에 다룬 유형은 제외)
2) write_topic: 원문 본문을 읽고, 이전과 무엇이 다른지 근거가 있을 때만 카드를 쓴다"""
import json
import re
import time
from datetime import datetime, timedelta

import requests

from .common import env

# 유형: 같은 유형이 며칠씩 이어지지 않게 하는 기준. 값은 해시태그
CATEGORIES = {
    "영상 생성": "#AI영상", "이미지, 디자인": "#AI이미지", "음성, 음악": "#AI음성", "3D, 월드": "#3D",
    "로봇": "#로봇", "에이전트": "#AI에이전트", "대화, 모델": "#AI모델", "코딩": "#AI코딩",
    "과학, 의료": "#AI연구", "검색, 앱": "#AI앱",
}

RANK_SYSTEM = """당신은 인스타그램 AI 채널의 편집장입니다. 하루에 소식 하나만 깊게 다룹니다.
독자는 AI에 관심은 있지만 개발자는 아닌 사람입니다. 후보에서 오늘 다룰 만한 소식을 좋은 순서대로 최대 8개 고릅니다.

좋은 소식의 기준 (중요한 순서)
1. 보는 순간 놀라운 결과가 있다. has_video가 true면 원문에 실제 시연 영상이 있다는 뜻이니 우선합니다.
2. 전에는 안 되던 것이 되거나, 확실히 나아진 점이 있다.
3. 일반인이 들어 본 회사나 제품이거나, 이름을 몰라도 결과만으로 이해된다.
4. hot 값이 있어 지금 화제다.

고르지 않는 것
- 흔한 기능의 반복. 예: 글이나 사진으로 영상을 만든다는 것뿐이고 새로운 점이 없는 모델
- 투자, 인사, 소송, 행사, 고객 사례, 튜토리얼, 기업용 관리 기능, 다른 클라우드 입점 소식, 벤치마크 점수뿐인 글
- 얼굴 바꾸기, 딥페이크, 성인용, 특정인 흉내
- AI가 핵심이 아닌 일반 회사 소식

category는 다음 중 하나를 글자 그대로 씁니다: {categories}
같은 발표를 다룬 후보가 여럿이면 candidate_ids에 함께 넣고, 블로그 글을 맨 앞에 둡니다.
brief는 이 소식을 한 줄로 알리는 문장입니다. 24자 이내, "~해요"체.

출력은 JSON 객체 하나만:
{{"topics": [{{"candidate_ids": ["..."], "product": "제품명 20자 이내", "category": "...", "brief": "..."}}]}}"""

WRITE_SYSTEM = """당신은 인스타그램 AI 채널의 작가입니다. 소식 하나를 원문 본문만 근거로 씁니다.
독자가 '전에는 이랬는데 이제 이렇게 되는구나'를 이해하고 저장하거나 친구에게 보내고 싶게 만드는 것이 목표입니다.

가장 중요한 규칙
- 원문에 이전 방식, 이전 버전, 기존 한계와 비교해 무엇이 달라졌는지 나와 있지 않으면 {{"usable": false, "reason": "이유"}}만 출력합니다.
- diff_quote에는 달라진 점의 근거가 되는 원문 문장을 원문 언어 그대로 한 문장 복사합니다.
- 숫자, 날짜, 기능을 지어내지 않습니다. 원문에 없는 내용은 비웁니다.
- 원문보다 세게 쓰지 않습니다. 원문에 없는 '만', '모든', '최초', '완벽'을 넣지 않고, 시험 결과나 일부 적용이면 그렇다고 밝힙니다.
- 에이전트, 프롬프트, 추론, 벤치마크 같은 용어는 쉬운 말로 바꿉니다. 예) 에이전트 → 알아서 일하는 AI, 프롬프트 → 시키는 말
- '글을 넣으면 영상이 나와요'처럼 누구나 아는 설명은 쓰지 않습니다. 이 기술만의 구체적인 내용을 씁니다.

항목
- cover_hook: 표지의 큰 글씨. 결과를 구체적으로 말합니다. 24자 이내. 낚시성 과장과 물음표 금지.
  좋은 예) "로봇 오리가 말귀를 알아들어요"  나쁜 예) "사진 한 장이 영상이 돼요"
- headline: 18자 이내 짧은 제목.
- body: 시연 영상 아래 붙는 설명. 화면에서 무엇을 보면 되는지. 60자 이내.
- before: 전에는 어땠나. 45자 이내.   - after: 이제는 어떻게 되나. 45자 이내.
- number: 원문에 인상적인 수치가 있을 때만. {{"value": "3배", "label": "어떤 조건에서 무엇이 달라진 수치인지 30자 이내. value의 숫자를 되풀이하지 않음", "quote": "수치가 나온 원문 문장 그대로"}}. 없으면 null.
- steps: 어떻게 동작하는지 정확히 3단계. 각 42자 이내. 어려운 말은 풀어 씁니다.
- notable: 눈여겨볼 점이나 원문이 밝힌 한계. 60자 이내.
- access: 지금 어디서 어떻게 볼 수 있나(공개 범위, 무료 여부). 원문에 있을 때만. 40자 이내. 없으면 "".
- question: 댓글로 답하기 쉬운 가벼운 질문. 30자 이내.
- company_tag: 회사나 제품 이름 해시태그 하나. 예) "#OpenAI"

문체: 친구에게 말하듯 "~예요", "~거든요". 한 문장은 28자 안팎. 업무나 회사에서 쓰는 법을 제안하지 않습니다.
가운뎃점, 긴 대시, 큰따옴표를 문구 안에 쓰지 않습니다. (quote 항목의 큰따옴표는 \\"로 적습니다.)

출력은 JSON 객체 하나만:
{{"usable": true, "diff_quote": "...", "cover_hook": "...", "headline": "...", "body": "...", "before": "...", "after": "...",
 "number": null, "steps": ["...", "...", "..."], "notable": "...", "access": "...", "question": "...", "company_tag": "#..."}}"""


# ---------- LLM 호출 ----------
def _post(url: str, headers: dict, payload: dict) -> dict:
    """서버가 잠시 바쁠 때(429, 5xx)만 두 번까지 다시 시도한다."""
    for wait in (10, 30, 0):
        r = requests.post(url, headers=headers, json=payload, timeout=180)
        if r.status_code not in (429, 500, 502, 503, 529) or not wait:
            break
        time.sleep(wait)
    if not r.ok:
        print("[LLM error]", r.status_code, r.text[:1000])
    r.raise_for_status()
    return r.json()


def _call_llm(system: str, user: str) -> str:
    if env("LLM_PROVIDER", "anthropic").lower() == "openai":
        d = _post("https://api.openai.com/v1/chat/completions",
                  {"Authorization": f"Bearer {env('OPENAI_API_KEY')}"},
                  {"model": env("LLM_MODEL", "gpt-6.3-astra"), "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        return d["choices"][0]["message"]["content"]
    d = _post("https://api.anthropic.com/v1/messages",
              {"x-api-key": env("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01",
               "content-type": "application/json"},
              {"model": env("LLM_MODEL", "claude-sonnet-5-5"), "max_tokens": 8000, "system": system,
               "messages": [{"role": "user", "content": user}]})
    return "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text")


def _ask(system: str, user: str) -> dict:
    for _ in range(3):  # 형식이 깨지면 다시 요청
        m = re.search(r"\{.*\}", _call_llm(system, user), re.S)
        try:
            return json.loads(m.group(0), strict=False) if m else {}
        except json.JSONDecodeError as e:
            print("[LLM] JSON 형식 오류:", e)
    return {}


def _strip_marks(s) -> str:
    return str(s or "").replace("·", ", ").replace("—", ", ").replace("–", "-").strip()


# ---------- 유형 반복 막기 ----------
GUESS = [("로봇", r"로봇|robot"), ("음성, 음악", r"음악|노래|음성|받아쓰|더빙|말해요|suno|lyria"),
         ("3D, 월드", r"3d|월드"), ("코딩", r"코딩|개발"), ("과학, 의료", r"과학|의학|물리|연구"),
         ("영상 생성", r"영상|애니메이션|video"), ("이미지, 디자인", r"이미지|그림|사진")]


def category_of(post: dict) -> str:
    """회차의 유형. 예전 회차는 유형 기록이 없어 대표 소식의 문구로 짐작한다."""
    if post.get("category"):
        return post["category"]
    c = (post.get("cards") or [{}])[0]
    text = " ".join([post.get("cover_hook") or "", c.get("headline", ""), c.get("product", "")])
    return next((name for name, pat in GUESS if re.search(pat, text, re.I)), "대화, 모델")


def recent_categories(posts: list[dict], dt: datetime, days: int) -> dict[str, int]:
    """최근 days일 안에 대표로 다룬 유형 → 며칠 전인지."""
    out: dict[str, int] = {}
    for p in posts:
        ago = (dt.date() - datetime.strptime(p["date"], "%Y-%m-%d").date()).days
        if 0 < ago <= days:
            cat = category_of(p)
            out[cat] = min(ago, out.get(cat, 99))
    return out


def order_topics(topics: list[dict], used: dict[str, int]) -> list[dict]:
    """최근에 안 다룬 유형만 쓴다. 하나도 없으면 가장 오래전에 다룬 유형부터 쓰되 어제, 그제 유형은 뺀다."""
    fresh = [t for t in topics if t["category"] not in used]
    if fresh:
        return fresh
    return sorted([t for t in topics if used[t["category"]] > 2], key=lambda t: -used[t["category"]])


# ---------- 1) 고르기 ----------
def rank_topics(cfg: dict, candidates: list[dict], posts: list[dict], dt: datetime) -> list[dict]:
    if not candidates:
        return []
    slim = [{**{k: c[k] for k in ("id", "source", "type", "title", "published")}, "summary": c["summary"][:500],
             "has_video": bool(c.get("videos") or c.get("video_file_url")),
             **({"hot": c["hot"]} if c.get("hot") else {})} for c in candidates]
    used = recent_categories(posts, dt, cfg.get("category_cooldown_days", 6))
    user = "후보 목록:\n" + json.dumps(slim, ensure_ascii=False, indent=1)
    hn = (cfg.get("_signals") or {}).get("hn", [])
    if hn:
        user += "\n\n지금 개발자 커뮤니티에서 화제인 글입니다. 순서를 정할 때만 참고합니다:\n" + "\n".join(f"- {x}" for x in hn)
    if used:
        user += "\n\n최근에 다룬 유형이라 되도록 피합니다: " + " / ".join(used)
    since = (dt - timedelta(days=14)).strftime("%Y-%m-%d")
    done = [c["product"] for p in posts if p["date"] >= since for c in p["cards"]]
    if done:
        user += "\n\n이미 소개한 제품입니다. 확실히 새로운 발표가 아니면 고르지 않습니다: " + ", ".join(done)

    by_id = {c["id"]: c for c in candidates}
    topics = []
    for t in _ask(RANK_SYSTEM.format(categories=" / ".join(CATEGORIES)), user).get("topics", []):
        ids = [i for i in t.get("candidate_ids", []) if i in by_id]
        if ids and t.get("category") in CATEGORIES:  # 후보에 없는 소식은 버린다
            topics.append({"ids": ids, "srcs": [by_id[i] for i in ids], "category": t["category"],
                           "product": _strip_marks(t.get("product")), "brief": _strip_marks(t.get("brief"))})
    ordered = order_topics(topics, used)
    # 위 소식이 모두 탈락하면 쓸 예비: 최근에 다룬 유형을 오래된 순서로
    spare = sorted([t for t in topics if t not in ordered], key=lambda t: -used[t["category"]])
    print("[유형 제한]", used, "| 후보", [(t["product"], t["category"]) for t in topics],
          "| 사용", [t["product"] for t in ordered], "| 예비", [t["product"] for t in spare])
    # 시연 영상이 확인된 소식을 앞에 둔다 (그 안에서는 편집 순서 유지)
    ordered.sort(key=lambda t: 0 if any(s.get("videos") or s.get("video_file_url") for s in t["srcs"]) else 1)
    return ordered + [{**t, "spare": True} for t in spare]


# ---------- 2) 쓰기 ----------
def _words(s: str) -> list[str]:
    return re.findall(r"[0-9a-z가-힣]+(?:\.[0-9]+)?", s.lower())


def quoted(quote: str, text: str, need: float = 0.75) -> bool:
    """근거 문장이 정말 원문에 있는지 확인한다 (세 단어 묶음이 75% 이상 일치)."""
    q, t = _words(quote or ""), _words(text)
    if len(q) < 4:
        return False
    grams = {tuple(t[i:i + 3]) for i in range(len(t) - 2)}
    hits = [tuple(q[i:i + 3]) in grams for i in range(len(q) - 2)]
    return sum(hits) / len(hits) >= need


def _number(n, text: str) -> dict | None:
    """수치는 근거 문장이 원문에 있고, 그 문장에 같은 숫자가 있을 때만 쓴다."""
    if not isinstance(n, dict) or not quoted(n.get("quote", ""), text):
        return None
    digits = re.findall(r"\d+(?:\.\d+)?", str(n.get("value", "")).replace(",", ""))
    in_quote = re.findall(r"\d+(?:\.\d+)?", n["quote"].replace(",", ""))
    if not digits or not all(d in in_quote for d in digits):
        return None
    return {"value": _strip_marks(n["value"]), "label": _strip_marks(n.get("label"))}


def write_topic(topic: dict, text: str) -> dict | None:
    """원문 본문으로 카드 하나를 쓴다. 이전과 다른 점의 근거가 없으면 None."""
    if len(text) < 300:
        print("[제외] 근거로 쓸 공식 글이 너무 짧음:", topic["product"], f"({len(text)}자)")
        return None
    main = topic["srcs"][0]
    r = _ask(WRITE_SYSTEM.format(), f"제품: {topic['product']}\n회사: {main['source']}\n제목: {main['title']}\n"
             f"게시일: {main['published'][:10]}\n시연 영상: " + ("있음" if any(s.get("videos") for s in topic["srcs"]) else
             "없음. body에는 화면을 보라는 말 대신 이 소식의 핵심을 한두 문장으로 씁니다.") + f"\n\n원문 본문:\n{text}")
    if not r.get("usable"):
        print("[제외] 달라진 점이 불분명:", topic["product"], "|", r.get("reason", ""))
        return None
    if not quoted(r.get("diff_quote", ""), text):
        print("[제외] 근거 문장이 원문에 없음:", topic["product"], "|", r.get("diff_quote", "")[:120])
        return None
    need = ("cover_hook", "headline", "body", "before", "after")
    if not all(str(r.get(k) or "").strip() for k in need):
        print("[제외] 빈 항목 있음:", topic["product"])
        return None
    srcs = topic["srcs"]
    steps = [_strip_marks(s) for s in (r.get("steps") or []) if str(s).strip()][:3]
    card = {k: _strip_marks(r.get(k)) for k in (*need, "notable", "access", "question")}
    yt = next((s["youtube_id"] for s in srcs if s.get("youtube_id")), "")
    vids = list(dict.fromkeys([v for s in srcs for v in (s.get("videos") or [])]
                              + [s["video_file_url"] for s in srcs if s.get("video_file_url")]))
    return {**card, "ids": topic["ids"], "product": topic["product"], "category": topic["category"],
            "tags": [topic["category"]], "steps": steps if len(steps) == 3 else [],
            "number": _number(r.get("number"), text), "company_tag": str(r.get("company_tag") or ""),
            "source": main["source"].replace(" YouTube", ""),
            "url": next((s["url"] for s in srcs if s["type"] == "blog"), main.get("page_url") or main["url"]),
            "youtube_id": yt, "video_url": f"https://www.youtube.com/watch?v={yt}" if yt else "",
            "image": next((s["image"] for s in srcs if s.get("image")), ""),
            "videos": vids, "published": main["published"]}
