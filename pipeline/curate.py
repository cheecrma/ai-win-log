"""2단계 선별, 작성: LLM이 후보 중 '새로 가능해진 기능'만 골라 카드로 쓴다."""
import json
import re

import requests

from .common import env

SYSTEM = """당신은 인스타그램 AI 신기술 카드뉴스 편집자입니다. 독자는 새로 나온 AI 기술 그 자체가 궁금한 사람입니다.
후보 목록(각 사 공식 블로그, 공식 YouTube 발표) 중에서 "이제 AI가 이것도 한다"를 말할 수 있는 새 기능, 새 모델, 새 데모만 고릅니다.

선별 규칙
- 매 회차 최소 {min_cards}장은 게시해야 하니, 후보가 충분하면 {min_cards}장 이상 고릅니다. 큰 발표가 적은 날은 기존 제품의 새 기능 업데이트, 실사용 데모, 연구 데모까지 넓혀서 고릅니다.
- 쓸 만한 발표를 중요한 순서대로 최대 {pool_cards}장까지 카드로 만듭니다. 실제 게시는 이 중 시연 영상을 구한 앞쪽 {target_cards}장 안팎만 쓰므로, 순서가 곧 우선순위입니다. 해당 없으면 빈 배열.
- 가장 중요한 기준: has_video가 true인 후보는 공식 페이지에서 실제 데모 영상을 확인한 것입니다. 카드는 실제 움직이는 시연 화면으로 나가므로, 쓸 만한 has_video 후보는 모두 앞쪽에 두고 has_video가 false인 후보는 그 뒤에만 둡니다. youtube_id만 있는 후보는 영상을 쓸 수 없으니 has_video가 false인 것과 같습니다.
- has_video 후보 안에서는 처음 보는 능력, 눈으로 보면 놀라운 기술(영상, 이미지, 음성 생성, 로봇, 에이전트 시연, 연구 데모)과 hot 값이 있는 화제를 먼저 둡니다.
- 같은 발표가 블로그 글과 YouTube 영상으로 모두 있으면 둘을 합치고 블로그 글을 포함합니다.
- Hugging Face 인기 데모는 무엇을 해볼 수 있는 데모인지 알 수 있을 때만 고릅니다.
- 후보가 충분하면 카드를 {pool_cards}장 가까이 만듭니다. 영상 확보에 실패하는 카드가 있어도 {min_cards}장 이상 남도록 넉넉히 만듭니다.
- 얼굴 바꾸기, 딥페이크, 성인용 도구, 특정인을 흉내 내는 도구는 고르지 않습니다.
- 투자, 인사, 소송, 행사 공지, 고객 사례 홍보, 벤치마크 숫자만 있는 글은 제외.
- 이미 나온 모델이 다른 클라우드나 플랫폼에 들어왔다는 소식(예: 어떤 모델이 Bedrock, SageMaker, Azure에서 제공), 사용법 가이드, 튜토리얼, 구축 방법 글, 관리 기능 같은 소소한 기업용 업데이트는 제외합니다.
- AI와 직접 관련된 발표만 고릅니다. 뉴스룸(삼성전자, SK텔레콤 등)의 일반 회사 소식, 하드웨어 출시, 사회공헌 글은 AI 기능이 핵심이 아니면 제외합니다. 한국 기업 발표도 같은 기준으로 고릅니다.
- 같은 발표를 다룬 후보가 여럿이면 하나로 합치고, 영상(youtube_id 또는 has_video)이 있는 후보를 대표로.
- 후보에 적힌 내용만 씁니다. 숫자, 날짜, 기능을 지어내지 않습니다.

문체 규칙 (중요)
하루 한 번, 오늘 가장 볼 만한 AI 소식만 깊이 있게 소개하는 게시물입니다. 독자가 끝까지 넘겨 보며 '아, 이게 이런 거구나' 하고 이해하게 만드는 것이 목표입니다.
카드 순서: 1번은 오늘 가장 눈길을 끄는 시연(실제 영상이 있고, 보는 순간 놀라운 것)으로 둡니다.

- cover_hook: 표지 맨 위에 크게 들어갈 한 줄. 1번 카드의 놀라운 지점을 궁금증이 생기게 말합니다. 22자 이내. 예) "글 한 줄이 영화 장면이 돼요", "AI가 이제 소리까지 봐요". 낚시성 과장, 물음표 남발 금지.
- headline: 카드 제목. 한 번에 꽂히는 짧은 한 줄. 18자 이내.
- body: 영상 바로 아래에 붙는 핵심 한두 문장. 무엇이 되는지만, 60자 이내. 문장 사이는 줄바꿈 문자(\\n).
- what: '무엇이 새롭나'. 이 기술이 무엇이고 이전에 안 되던 무엇이 되는지. 1~2문장, 70자 이내.
- how: '어떻게 동작하나'. 입력과 출력, 원리, 구조를 쉬운 말로. 어려운 용어는 한 번 풀어서. 1~2문장, 80자 이내.
- why: '눈여겨볼 점'. 데모에서 인상적인 장면, 성능 수치, 공개 방식(오픈 모델, 무료 데모 등). 후보에 있는 사실만. 1~2문장, 70자 이내.
- 모든 문장은 친구에게 설명하듯 대화체("~예요", "~거든요", "~했죠")로, 한 문장 28자 안팎으로 짧게 끊습니다.
  업무, 현장, 회사, 실무에 어떻게 쓸지 제안하는 문장과 "~해보세요" 같은 권유는 쓰지 않습니다.
- 모든 문구 안에는 큰따옴표(")를 쓰지 않습니다. 강조가 필요하면 작은따옴표(')를 씁니다. 출력은 반드시 올바른 JSON이어야 합니다.
- media_label: 영상 창 제목처럼 붙일 짧은 설명. 14자 이내.
- 가운뎃점(·)과 긴 대시(—)는 쓰지 않습니다. 과장 금지.

출력은 JSON 객체 하나만:
{{"cover_hook": "...",
  "caption_intro": "게시물 캡션 첫 줄. cover_hook과 같은 내용으로 피드에서 멈춰 보게 하는 한 줄(30자 이내, 이모지 1개 가능)",
  "question": "기술 자체에 대한 가벼운 질문 한 줄(30자 이내). 업무 활용을 묻지 않습니다",
  "cards": [{{
    "candidate_ids": ["대표 후보 id", "합친 후보 id..."],
    "product": "제품 또는 모델명(20자 이내)",
    "headline": "...", "body": "...", "what": "...", "how": "...", "why": "...", "media_label": "...",
    "tags": ["멀티모달","음성","영상","에이전트","오픈웨이트","로보틱스","코딩","이미지" 중 1~3개]
  }}]}}"""


def _call_llm(system: str, user: str) -> str:
    provider = env("LLM_PROVIDER", "anthropic").lower()
    if provider == "openai":
        r = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {env('OPENAI_API_KEY')}"},
            json={
                "model": env("LLM_MODEL", "gpt-6.3-astra"),
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
            timeout=180,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": env("ANTHROPIC_API_KEY"),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": env("LLM_MODEL", "claude-sonnet-5-5"),
            "max_tokens": 8000,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        },
        timeout=180,
    )
    if not r.ok:
        print("[LLM error]", r.status_code, r.text[:1000])
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"cards": []}
    try:
        return json.loads(m.group(0), strict=False)  # 문자열 안 줄바꿈은 허용
    except json.JSONDecodeError as e:
        print("[LLM] JSON 형식 오류:", e)
        return None


def _strip_marks(s: str) -> str:
    return s.replace("·", ", ").replace("—", ", ").replace("–", "-").strip()


def curate(cfg: dict, candidates: list[dict], recent: list[str] | None = None) -> dict:
    empty = {"cover_hook": "", "caption_intro": "", "question": "", "cards": []}
    if not candidates:
        return empty

    slim = [
        {**{k: c[k] for k in ("id", "source", "type", "title", "published", "summary", "youtube_id")},
         "has_video": bool(c.get("videos") or c.get("video_file_url")), **({"hot": c["hot"]} if c.get("hot") else {})}
        for c in candidates
    ]
    system = SYSTEM.format(max_cards=cfg.get("max_cards", 9), target_cards=cfg.get("target_cards", 7),
                           pool_cards=cfg.get("pool_cards", 15), min_cards=cfg.get("min_cards", 5),
                           angle=cfg.get("angle", "실무 활용 아이디어"))
    user = "후보 목록:\n" + json.dumps(slim, ensure_ascii=False, indent=1)
    sig = cfg.get("_signals") or {}
    if sig.get("hn") or sig.get("hf_models"):
        user += ("\n\n지금 화제인 것(개발자 커뮤니티 Hacker News 인기 글, Hugging Face 인기 모델)입니다. "
                 "이 목록과 같은 기술을 다루는 후보는 앞에 둡니다. 이 목록 자체는 카드로 만들지 않습니다:\n"
                 + "\n".join(f"- {x}" for x in sig.get("hn", []) + sig.get("hf_models", [])))
    if recent:
        user += ("\n\n최근 3일 안에 이미 소개한 제품입니다. 같은 발표를 다룬 후보는 고르지 않습니다. "
                 "같은 제품이라도 확실히 새로운 기능 발표면 고를 수 있습니다:\n" + ", ".join(recent))
    result = None
    for _ in range(3):  # 형식이 깨지면 다시 요청
        result = _parse_json(_call_llm(system, user))
        if result is not None:
            break
    if result is None:
        result = {"caption_intro": "", "question": "", "cards": []}

    by_id = {c["id"]: c for c in candidates}
    cards = []
    for card in result.get("cards", [])[: max(cfg.get("pool_cards", 15), cfg.get("max_cards", 9))]:
        ids = [i for i in card.get("candidate_ids", []) if i in by_id]
        if not ids:
            continue  # 후보에 없는 카드는 버린다 (지어낸 내용 방지)
        srcs = [by_id[i] for i in ids]
        main = next((s for s in srcs if s["youtube_id"] or s.get("video_file_url")), srcs[0])
        cards.append({
            "ids": ids,
            "product": _strip_marks(card.get("product", "")),
            "headline": _strip_marks(card.get("headline", "")),
            "body": _strip_marks(card.get("body", "")),
            "what": _strip_marks(card.get("what", "")),
            "how": _strip_marks(card.get("how", "")),
            "why": _strip_marks(card.get("why", "")),
            "media_label": _strip_marks(card.get("media_label", "")),
            "tags": card.get("tags", [])[:3],
            "source": main["source"].replace(" YouTube", ""),
            "url": next((s["url"] for s in srcs if s["type"] == "blog"),
                        next((s["page_url"] for s in srcs if s.get("page_url")), main["url"])),
            "video_url": main["url"] if main["type"] == "youtube" else (
                f"https://www.youtube.com/watch?v={main['youtube_id']}" if main["youtube_id"] else ""),
            "youtube_id": main["youtube_id"],
            "video_file_url": next((s["video_file_url"] for s in srcs if s.get("video_file_url")), ""),
            "image": next((s["image"] for s in srcs if s["type"] == "blog" and s["image"]), main["image"]),
            "published": main["published"],
            **({"videos": [v for s in srcs for v in s.get("videos", [])]}
               if any("videos" in s for s in srcs) else {}),
        })
    # 실제 데모 영상을 확인한 카드를 항상 앞에 둔다 (같은 묶음 안에서는 편집 순서 유지)
    cards.sort(key=lambda c: 0 if c.get("videos") or c.get("video_file_url") else 1)
    return {"cover_hook": _strip_marks(result.get("cover_hook", "")),
            "caption_intro": _strip_marks(result.get("caption_intro", "")),
            "question": _strip_marks(result.get("question", "")), "cards": cards}
