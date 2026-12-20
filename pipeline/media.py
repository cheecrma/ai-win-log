"""본문 상단에 넣을 공식 미디어 준비.
순서: 공식 페이지의 데모 영상(mp4, webm, m3u8) 5~8초 → 공식 대표 이미지(og:image) → 공식 페이지 화면 캡처.
각 사 공식 발표 페이지의 자료만 쓰고, YouTube 영상은 내려받지 않는다(링크로만 안내)."""
import json
import re
import subprocess
import tempfile
from pathlib import Path

import requests

UA = {"User-Agent": "Mozilla/5.0 (ai-trend-feed bot)"}
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
VIDEO_URL_RE = re.compile(r"\.(mp4|webm|m3u8)(\?|$)", re.I)
# YouTube, Vimeo 영상은 약관상 내려받지 않는다
BLOCKED_HOSTS = ("youtube.com", "youtu.be", "googlevideo.com", "ytimg.com", "vimeo.com", "vimeocdn.com")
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


def _trim_clip(src, dest: Path) -> bool:
    """앞 1초를 건너뛰고 7초만, 소리 없이 자른다. src는 파일 경로나 영상 주소(스트리밍 포함)."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if isinstance(src, str) and src.startswith("http"):
        cmd += ["-user_agent", BROWSER_UA]
    cmd += ["-ss", "1", "-i", str(src), "-t", str(CLIP_SECONDS),
            "-an", "-vf", "scale=1280:-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", str(dest)]
    try:
        ok = subprocess.run(cmd, timeout=180).returncode == 0
    except subprocess.TimeoutExpired:
        return False
    return ok and dest.exists() and dest.stat().st_size > 10_000


def _video_ok(clip: Path) -> bool:
    """아이콘 같은 작은 장식 영상은 거른다 (가로 480px 이상, 2초 이상)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "stream=width:format=duration", "-of", "json", str(clip)],
                             capture_output=True, text=True, timeout=30).stdout
        info = json.loads(out or "{}")
        width = int((info.get("streams") or [{}])[0].get("width", 0))
        dur = float(info.get("format", {}).get("duration", 0))
        return width >= 480 and dur >= 2
    except (ValueError, subprocess.TimeoutExpired):
        return False


def _blocked(url: str) -> bool:
    return any(h in url for h in BLOCKED_HOSTS)


def find_page_videos(url: str) -> list[str]:
    """공식 페이지를 브라우저로 열어 실제로 불러오는 영상 주소(mp4, webm, m3u8)를 모은다."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return []
    found: list[str] = []

    def add(u: str) -> None:
        if u and u.startswith("http") and not _blocked(u) and u not in found:
            found.append(u)

    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1440, "height": 900}, user_agent=BROWSER_UA)

            def on_response(resp):
                ctype = (resp.headers or {}).get("content-type", "")
                if VIDEO_URL_RE.search(resp.url) or ctype.startswith("video/") or "mpegurl" in ctype:
                    add(resp.url.split("#")[0])

            pg.on("response", on_response)
            pg.goto(url, wait_until="domcontentloaded", timeout=45_000)
            for _ in range(6):  # 스크롤해야 불러오는 영상까지
                pg.mouse.wheel(0, 900)
                pg.wait_for_timeout(1200)
            srcs = pg.evaluate("""() => [...document.querySelectorAll('video, video source')]
                .map(v => v.currentSrc || v.src || v.getAttribute('src') || '')""")
            for s_ in srcs:
                add(s_)
            b.close()
    except Exception as e:  # 영상 탐색 실패는 치명적이지 않음
        print("[영상 탐색 실패]", url, e)

    def rank(u: str) -> int:
        m = VIDEO_URL_RE.search(u)
        return {"mp4": 0, "webm": 1, "m3u8": 2}.get(m.group(1).lower(), 3) if m else 3

    # m3u8 조각 파일(.ts, .m4s)은 VIDEO_URL_RE에 안 걸리므로 목록 주소만 남는다
    return sorted(found, key=rank)[:6]


def _probe_ok(url: str) -> bool:
    """영상 주소가 쓸 만한지(가로 480px 이상, 2초 이상) 내려받지 않고 머리 정보만 본다."""
    cmd = ["ffprobe", "-v", "error", "-user_agent", BROWSER_UA, "-rw_timeout", "10000000",
           "-select_streams", "v:0", "-show_entries", "stream=width:format=duration", "-of", "json", url]
    try:
        info = json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout or "{}")
        width = int((info.get("streams") or [{}])[0].get("width", 0))
        dur = float(info.get("format", {}).get("duration", 0) or 0)
        return width >= 480 and (dur >= 2 or ".m3u8" in url)
    except (ValueError, subprocess.TimeoutExpired):
        return False


def _probe_one(url: str) -> list[str]:
    good = []
    for u in find_page_videos(url)[:4]:
        if _probe_ok(u):
            good.append(u)
        if len(good) >= 2:
            break
    return good


def _probe_proc(url: str, limit: int = 90) -> list[str]:
    """후보 하나를 별도 프로세스로 확인하고, limit초가 넘으면 브라우저까지 통째로 끝낸다."""
    import os
    import signal
    import sys
    p = subprocess.Popen([sys.executable, "-m", "pipeline.media", url], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=limit)
        last = (out or "").strip().splitlines()[-1:] or ["[]"]
        return json.loads(last[0]) if last[0].startswith("[") else []
    except (subprocess.TimeoutExpired, ValueError):
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        return []


def probe_videos(candidates: list[dict], workers: int = 4, budget: int = 420) -> None:
    """선별 전에 후보마다 공식 페이지에 실제 데모 영상이 있는지 미리 확인해 c['videos']에 넣는다.
    YouTube만 있는 발표는 영상을 내려받지 않으므로 영상 없음으로 본다. 전체 budget초 안에 끝낸다."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    start = time.monotonic()
    jobs = {}
    for c in candidates:
        page = c.get("page_url") if c.get("type") == "youtube" else c.get("url")
        if page and not _blocked(page):
            jobs[c["id"]] = page
    found: dict[str, list[str]] = {}

    def run(cid: str) -> None:
        if time.monotonic() - start > budget:
            return  # 시간이 다 되면 남은 후보는 확인하지 않는다 (카드 만들 때 다시 찾음)
        found[cid] = _probe_proc(jobs[cid])

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(run, jobs))
    for c in candidates:
        if c["id"] in jobs and c["id"] not in found:
            continue
        vids = list(found.get(c["id"], []))
        if c.get("video_file_url") and not _blocked(c["video_file_url"]) and c["video_file_url"] not in vids:
            vids.insert(0, c["video_file_url"])
        c["videos"] = vids
    n = sum(1 for c in candidates if c.get("videos"))
    print(f"[영상 확인] 후보 {len(candidates)}건 중 {len(found)}건 확인, 실제 데모 영상 있음 {n}건 "
          f"({int(time.monotonic() - start)}초)")


BLOCK_TITLES = ("just a moment", "attention required", "access denied", "verify you are human")


def _screenshot(url: str, dest: Path, element: bool = True) -> bool:
    """공식 페이지 캡처. element=True면 본문 속 가장 큰 그림(사진, 도표)만 잘라서 찍는다."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1, user_agent=BROWSER_UA)
            pg.goto(url, wait_until="domcontentloaded", timeout=45_000)
            pg.wait_for_timeout(2500)
            if any(t in (pg.title() or "").lower() for t in BLOCK_TITLES):
                print("[캡처 차단]", url)
                b.close()
                return False
            for _ in range(4):  # 늦게 뜨는 그림까지 불러온다
                pg.mouse.wheel(0, 900)
                pg.wait_for_timeout(700)
            pg.evaluate("window.scrollTo(0, 0)")
            pg.wait_for_timeout(500)
            ok = False
            if element:
                h = pg.evaluate_handle("""() => {
                    const bad = el => el.closest('header, nav, footer, aside, [role=banner], [role=navigation]');
                    const skip = /logo|avatar|icon|author|profile/i;
                    const els = [...document.querySelectorAll('main img, article img, main picture, article picture, main figure, article figure, img')];
                    let best = null, bestArea = 0;
                    for (const el of els) {
                        if (bad(el)) continue;
                        const r = el.getBoundingClientRect();
                        const alt = (el.getAttribute('alt') || '') + ' ' + (el.className || '');
                        if (r.width < 480 || r.height < 260 || skip.test(alt)) continue;
                        const area = r.width * Math.min(r.height, 1200);
                        if (area > bestArea) { best = el; bestArea = area; }
                    }
                    return best;
                }""")
                el = h.as_element()
                if el:
                    el.scroll_into_view_if_needed()
                    pg.wait_for_timeout(800)
                    el.screenshot(path=str(dest))
                    ok = True
            if not ok and not element:
                pg.mouse.wheel(0, 500)  # 상단 메뉴를 피해 본문이 보이게
                pg.wait_for_timeout(800)
                pg.screenshot(path=str(dest))
                ok = True
            b.close()
        return ok and dest.exists() and dest.stat().st_size > 10_000
    except Exception as e:  # 캡처 실패는 치명적이지 않음
        print("[캡처 실패]", url, e)
        return False


HIDE_FIXED_JS = """() => {
    for (const el of document.querySelectorAll('body *')) {
        const p = getComputedStyle(el).position;
        if (p === 'fixed' || p === 'sticky') el.style.setProperty('display', 'none', 'important');
    }
    for (const el of [document.documentElement, document.body]) el.style.setProperty('overflow', 'auto', 'important');
}"""
START_JS = """() => {
    const h = document.querySelector('article h1, main h1, h1');
    return h ? Math.max(0, h.getBoundingClientRect().top + window.scrollY - 60) : 0;
}"""
SCROLL_JS = """(dist) => new Promise(done => {
    const y0 = window.scrollY, t0 = performance.now(), dur = %d;
    const step = t => {
        const k = Math.min(1, (t - t0) / dur);
        const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
        window.scrollTo(0, y0 + dist * e);
        if (k < 1) requestAnimationFrame(step); else done();
    };
    requestAnimationFrame(step);
})""" % (CLIP_SECONDS * 1000)


def page_scroll_clip(url: str, dest: Path) -> bool:
    """데모 영상이 없을 때: 공식 글 페이지를 위에서 아래로 천천히 내리는 화면을 7초 영상으로 녹화한다."""
    if not url or _blocked(url):
        return False
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    import time
    rec = TMP / f"{dest.stem}-rec"
    rec.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 1280, "height": 800}, user_agent=BROWSER_UA,
                                record_video_dir=str(rec), record_video_size={"width": 1280, "height": 800})
            pg = ctx.new_page()
            t0 = time.monotonic()
            pg.goto(url, wait_until="domcontentloaded", timeout=45_000)
            pg.wait_for_timeout(3500)
            if any(t in (pg.title() or "").lower() for t in BLOCK_TITLES):
                print("[스크롤 영상 차단]", url)
                ctx.close()
                b.close()
                return False
            pg.evaluate(HIDE_FIXED_JS)  # 쿠키 배너, 고정 메뉴처럼 화면을 가리는 요소 숨김
            top = pg.evaluate(START_JS)
            pg.evaluate(f"window.scrollTo(0, {top})")
            pg.wait_for_timeout(1200)
            start = time.monotonic() - t0
            height = pg.evaluate("document.documentElement.scrollHeight")
            dist = max(0, min(2600, height - top - 800))
            pg.evaluate(SCROLL_JS, dist)
            pg.wait_for_timeout(400)
            video = pg.video
            ctx.close()
            raw = video.path() if video else None
            b.close()
        if not raw:
            return False
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(raw),
               "-t", str(CLIP_SECONDS), "-an", "-vf", "scale=1280:-2", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(dest)]
        ok = subprocess.run(cmd, timeout=180).returncode == 0
        return ok and dest.exists() and _video_ok(dest)
    except Exception as e:  # 녹화 실패는 치명적이지 않음
        print("[스크롤 영상 실패]", url, e)
        return False


def image_motion_clip(img: Path, dest: Path) -> bool:
    """대표 이미지를 천천히 확대하는 7초 영상으로 만든다."""
    frames = CLIP_SECONDS * 30
    vf = ("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
          f"zoompan=z='min(zoom+0.0007,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1280x720:fps=30")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(img), "-vf", vf, "-frames:v", str(frames),
           "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(dest)]
    try:
        ok = subprocess.run(cmd, timeout=180).returncode == 0
    except subprocess.TimeoutExpired:
        return False
    return ok and dest.exists() and _video_ok(dest)


def scroll_fill(card: dict, key: str) -> dict:
    """영상 카드가 모자랄 때 채우는 용도: 공식 글 페이지 스크롤 영상, 그게 막히면 대표 이미지 확대 영상."""
    TMP.mkdir(parents=True, exist_ok=True)
    clip = TMP / f"{key}-scroll.mp4"
    if page_scroll_clip(card.get("url", ""), clip):
        print("[스크롤 영상]", key, card.get("url", "")[:120])
        return {"kind": "video", "path": clip, "fill": True}
    # 사이트가 자동 브라우저를 막거나 유튜브 영상만 있는 발표: 공식 대표 이미지나 영상 썸네일을 천천히 확대
    urls = []
    if card.get("youtube_id"):
        urls += [f"https://i.ytimg.com/vi/{card['youtube_id']}/maxresdefault.jpg",
                 f"https://i.ytimg.com/vi/{card['youtube_id']}/hqdefault.jpg"]
    if card.get("image"):
        urls.append(card["image"])
    for i, u in enumerate(urls):
        src = TMP / f"{key}-still{i}"
        if _download(u, src, 20) and _fresh(key, src):
            motion = TMP / f"{key}-motion.mp4"
            if image_motion_clip(src, motion):
                print("[이미지 영상]", key, u[:120])
                return {"kind": "video", "path": motion, "fill": True}
    return {"kind": "none", "path": None}


_USED: dict[str, set] = {}


def _digest(path: Path) -> str:
    import hashlib
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _fresh(key: str, path: Path) -> bool:
    """같은 게시물 안에서 이미 쓴 그림이면 False (서로 다른 카드에 같은 썸네일 방지)."""
    pid = key.rsplit("-", 1)[0]
    used = _USED.setdefault(pid, set())
    dg = _digest(path)
    if dg in used:
        return False
    used.add(dg)
    return True


def prepare(card: dict, key: str, video_only: bool = False) -> dict:
    """카드에 쓸 미디어를 준비해 {'kind': 'video'|'image'|'none', 'path': 로컬 경로}로 돌려준다."""
    TMP.mkdir(parents=True, exist_ok=True)
    candidates = [card["video_file_url"]] if card.get("video_file_url") else []
    if card.get("videos") is not None:  # 선별 전에 미리 확인한 영상
        candidates += [u for u in card["videos"] if u not in candidates]
    elif card.get("url"):
        candidates += [u for u in find_page_videos(card["url"]) if u not in candidates]
    for n, vurl in enumerate(candidates):
        used_v = _USED.setdefault(key.rsplit("-", 1)[0] + "#video", set())
        if _blocked(vurl) or vurl in used_v:
            continue
        clip = TMP / f"{key}-clip{n}.mp4"
        if _trim_clip(vurl, clip) and _video_ok(clip):
            used_v.add(vurl)
            print("[영상]", key, vurl[:120])
            return {"kind": "video", "path": clip}
    if video_only:
        print("[영상 없음, 제외]", card.get("product", ""), card.get("url", ""))
        return {"kind": "none", "path": None}
    # 영상이 없으면: 본문 속 그림 캡처 → 대표 이미지(og:image) → 본문 화면 캡처
    if card.get("url"):
        shot = TMP / f"{key}-el.png"
        if _screenshot(card["url"], shot, element=True) and _fresh(key, shot):
            print("[본문 그림 캡처]", key)
            return {"kind": "image", "path": shot}
    if card.get("image"):
        img = TMP / f"{key}-img"
        if _download(card["image"], img, max_mb=15) and _fresh(key, img):
            return {"kind": "image", "path": img}
    if card.get("url"):
        shot = TMP / f"{key}-page.png"
        if _screenshot(card["url"], shot, element=False) and _fresh(key, shot):
            print("[화면 캡처]", key)
            return {"kind": "image", "path": shot}
    return {"kind": "none", "path": None}


if __name__ == "__main__":  # 영상 확인용: python -m pipeline.media URL
    import sys
    print(json.dumps(_probe_one(sys.argv[1])))
