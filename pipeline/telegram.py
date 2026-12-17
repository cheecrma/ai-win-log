"""텔레그램 채널 게시: 카드 이미지 앨범 + 원문, 영상 링크 메시지."""
import html
import json

import requests

from .common import DOCS, env


def _api(method: str) -> str:
    return f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/{method}"


def post_telegram(post: dict, cfg: dict) -> bool:
    chat = env("TELEGRAM_CHAT_ID")  # 예: @my_ai_channel
    if not env("TELEGRAM_BOT_TOKEN") or not chat:
        print("[텔레그램] 토큰 또는 채널이 없어 건너뜀")
        return False

    # 1) 카드 이미지 앨범 (최대 10장)
    files, media = {}, []
    for i, rel in enumerate(post["images"][:10]):
        key = f"img{i}"
        files[key] = open(DOCS / rel, "rb")
        media.append({"type": "video" if rel.endswith(".mp4") else "photo", "media": f"attach://{key}"})
    try:
        r = requests.post(_api("sendMediaGroup"), data={"chat_id": chat, "media": json.dumps(media)},
                          files=files, timeout=60)
    finally:
        for f in files.values():
            f.close()
    if not r.ok:
        print("[텔레그램] 앨범 실패:", r.text)
        return False

    # 2) 카드별 원문, 영상 링크
    lines = [f"<b>{html.escape(post['date'])} {html.escape(post['slot'])} 정리</b>", ""]
    for i, c in enumerate(post["cards"], 1):
        lines.append(f"<b>{i}. {html.escape(c['product'])}</b>  {html.escape(c['headline'])}")
        links = [f'<a href="{html.escape(c["url"])}">원문</a>']
        if c.get("video_url"):
            links.append(f'<a href="{html.escape(c["video_url"])}">▶ 데모 영상</a>')
        lines.append(" | ".join(links))
        lines.append("")
    lines.append(f'<a href="{html.escape(cfg["site_url"])}">지난 피드 전체 보기</a>')
    r = requests.post(_api("sendMessage"), data={
        "chat_id": chat, "text": "\n".join(lines), "parse_mode": "HTML",
        "disable_web_page_preview": "false",
    }, timeout=30)
    if not r.ok:
        print("[텔레그램] 링크 메시지 실패:", r.text)
    return r.ok
