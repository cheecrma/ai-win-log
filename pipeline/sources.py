"""출처 판별: 회사가 직접 올린 자료만 후보로 쓰고, 표기도 실제 출처대로 한다.
Hugging Face는 누구나 모델을 올릴 수 있어서, 주소만 보고 '공식 발표'라고 쓰면 틀린 표기가 된다."""
import re
from urllib.parse import urlparse

# 회사 공식 도메인
OFFICIAL = {
    "openai.com": "OpenAI", "anthropic.com": "Anthropic", "deepmind.google": "Google DeepMind",
    "blog.google": "Google AI", "research.google": "Google AI", "ai.meta.com": "Meta AI",
    "mistral.ai": "Mistral AI", "x.ai": "xAI", "nvidia.com": "NVIDIA",
    "github.blog": "GitHub", "qwenlm.github.io": "Qwen", "deepseek.com": "DeepSeek",
    "runwayml.com": "Runway", "runway.com": "Runway", "lumalabs.ai": "Luma AI", "bfl.ai": "Black Forest Labs",
    "elevenlabs.io": "ElevenLabs", "stability.ai": "Stability AI", "machinelearning.apple.com": "Apple",
    "microsoft.com": "Microsoft AI", "suno.com": "Suno", "cohere.com": "Cohere", "perplexity.ai": "Perplexity",
}

# Hugging Face에서 회사, 연구소가 직접 운영하는 계정. 여기 없는 계정(개인, 합성 모델)은 쓰지 않는다.
OFFICIAL_HF = {
    "openai": "OpenAI", "google": "Google", "facebook": "Meta AI", "meta-llama": "Meta AI",
    "microsoft": "Microsoft", "nvidia": "NVIDIA", "apple": "Apple", "qwen": "Qwen",
    "mistralai": "Mistral AI", "deepseek-ai": "DeepSeek", "minimaxai": "MiniMax", "zai-org": "Z.ai",
    "moonshotai": "Moonshot AI", "tencent": "Tencent", "bytedance": "ByteDance", "bytedance-seed": "ByteDance",
    "wan-ai": "Wan", "black-forest-labs": "Black Forest Labs", "stabilityai": "Stability AI",
    "lightricks": "Lightricks", "ideogram-ai": "Ideogram", "coherelabs": "Cohere", "ibm-granite": "IBM",
    "allenai": "Ai2", "neuphonic": "Neuphonic", "kyutai": "Kyutai",
    "huggingfacetb": "Hugging Face", "huggingface": "Hugging Face", "lerobot": "Hugging Face",
    "lgai-exaone": "LG AI연구원", "naver-hyperclovax": "네이버", "upstage": "업스테이지",
    "kakaocorp": "카카오", "skt": "SK텔레콤",
}

# 성인용, 얼굴 바꾸기처럼 소개하지 않을 것
BAD_RE = re.compile(r"face[\s_-]?swap|deepfake|nsfw|uncensored|abliterated|undress|nude|porn|hentai|"
                    r"(?<![a-z])(?:10)?eros", re.I)


def _host(url: str) -> str:
    h = urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def official_name(url: str) -> str:
    """공식 출처면 회사 이름, 아니면 빈 문자열."""
    h = _host(url)
    if h == "huggingface.co":
        parts = [p for p in urlparse(url).path.split("/") if p]
        if not parts:
            return ""
        if parts[0] == "blog":
            if len(parts) == 2:
                return "Hugging Face"            # 허깅페이스 자체 글
            return OFFICIAL_HF.get(parts[1].lower(), "") if len(parts) > 2 else ""
        if parts[0] in ("spaces", "datasets"):
            return OFFICIAL_HF.get(parts[1].lower(), "") if len(parts) > 2 else ""
        return OFFICIAL_HF.get(parts[0].lower(), "") if len(parts) > 1 else ""
    for dom, name in OFFICIAL.items():
        if h == dom or h.endswith("." + dom):
            return name
    return ""


def allowed(item: dict) -> bool:
    """후보로 써도 되는 글인지. config.json에 등록한 회사 피드는 믿고, Hugging Face는 계정까지 확인한다."""
    if BAD_RE.search(item.get("title", "") + " " + item.get("url", "")):
        return False
    return bool(official_name(item["url"])) if _host(item["url"]) == "huggingface.co" else True


def source_label(card: dict) -> str:
    """화면과 캡션에 쓰는 출처 표기. 공식이 아닌 자료에는 '공식'을 붙이지 않는다."""
    url, name = card.get("url", ""), card.get("source", "")
    if _host(url) != "huggingface.co":
        return f"{name} 공식 발표"
    owner = official_name(url)
    return f"{owner} 공식 공개" if owner else f"{name} 개인 공개 모델"
