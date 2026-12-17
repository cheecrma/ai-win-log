"""본문 상단에 넣을 공식 미디어 준비.
순서: 공식 페이지의 데모 영상(mp4) 5~8초 → 공식 대표 이미지(og:image) → 공식 페이지 화면 캡처.
각 사 공식 발표 페이지의 자료만 쓰고, YouTube 영상은 내려받지 않는다(링크로만 안내)."""
import subprocess
import tempfile
from pathlib import Path

import requests

UA = {"User-Agent": "Mozilla/5.0 (ai-trend-feed bot)"}
TMP = Path(tempfile.gettempdir()) / "ai-trend-media"
CLIP_SECONDS = 7


def _download(url: str, dest: Path, max_mb: int = 60) -> bool:
    try:
        with requests.get(url, headers=UA, timeout=30, stream=True) as r:
            r.raise_for_status()
            size = 0
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    size += len(chunk)
                    if size > max_mb * 1024 * 1024:
                        break
                    f.write(chunk)
        return dest.stat().st_size > 10_000
    except (requests.RequestException, OSError):
        return False


def _trim_clip(src: Path, dest: Path) -> bool:
    """앞 1초를 건너뛰고 7초만, 소리 없이 자른다."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", str(src), "-t", str(CLIP_SECONDS),
           "-an", "-vf", "scale=1280:-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
           "-pix_fmt", "yuv420p", str(dest)]
    return subprocess.run(cmd).returncode == 0 and dest.exists()


def _screenshot(url: str, dest: Path) -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
            pg.goto(url, wait_until="networkidle", timeout=45_000)
            pg.wait_for_timeout(1500)
            pg.screenshot(path=str(dest))
            b.close()
        return True
    except Exception as e:  # 캡처 실패는 치명적이지 않음
        print("[캡처 실패]", url, e)
        return False


def prepare(card: dict, key: str) -> dict:
    """카드에 쓸 미디어를 준비해 {'kind': 'video'|'image'|'none', 'path': 로컬 경로}로 돌려준다."""
    TMP.mkdir(parents=True, exist_ok=True)
    if card.get("video_file_url"):
        raw, clip = TMP / f"{key}-raw.mp4", TMP / f"{key}-clip.mp4"
        if _download(card["video_file_url"], raw) and _trim_clip(raw, clip):
            return {"kind": "video", "path": clip}
    if card.get("image"):
        img = TMP / f"{key}-img"
        if _download(card["image"], img, max_mb=15):
            return {"kind": "image", "path": img}
    if card.get("url"):
        shot = TMP / f"{key}-shot.png"
        if _screenshot(card["url"], shot):
            return {"kind": "image", "path": shot}
    return {"kind": "none", "path": None}
