"""시연 영상 준비. 각 사 공식 발표 페이지의 자료만 쓰고, YouTube 영상은 내려받지 않는다(링크로만 안내).
순서: 공식 페이지의 데모 영상(mp4, webm, m3u8) → 공식 글 화면 스크롤 → 대표 이미지 확대."""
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
CLIP_SECONDS = 9          # 글 화면 스크롤, 이미지 확대 영상 길이
MASTER_SECONDS = 45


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


def _master(src, dest: Path) -> bool:
    """데모 영상 앞부분 45초를 가로 1920까지 살려 저장한다. 쓸 구간은 footage.best_window가 고른다."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if isinstance(src, str) and src.startswith("http"):
        cmd += ["-user_agent", BROWSER_UA]
    cmd += ["-i", str(src), "-t", str(MASTER_SECONDS), "-an", "-vf", "scale='min(1920,iw)':-2,fps=30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(dest)]
    try:
        ok = subprocess.run(cmd, timeout=240).returncode == 0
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


# 쿠키 안내: 거부 버튼이 있으면 누르고, 남은 팝업은 숨긴다. 팝업이 shadow DOM이나 늦게 뜨는 요소여도 찾는다.
CONSENT_JS = """() => {
    const word = /cookie|consent|쿠키|개인정보 처리/i;
    const no = /^(no,? thanks|reject( all)?( cookies)?|decline( all)?|refuse( all)?|(use )?(only )?necessary( cookies)?( only)?|모두 거부|거부|필수만.*)$/i;
    const all = [];
    const walk = root => { for (const el of root.querySelectorAll('*')) { all.push(el); if (el.shadowRoot) walk(el.shadowRoot); } };
    walk(document);
    const text = el => (el.innerText || el.textContent || '').trim();
    const popup = el => {            // 화면에 떠 있는 상자인지: 자신이나 바깥 요소가 고정 위치
        for (let e = el; e; e = e.parentElement || (e.getRootNode() && e.getRootNode().host)) {
            const p = getComputedStyle(e).position;
            if (p === 'fixed' || p === 'sticky' || e.tagName === 'DIALOG' || e.getAttribute('role') === 'dialog') return e;
        }
        return null;
    };
    let clicked = false;
    for (const el of all) {
        if (clicked || !(el.matches('button, a, [role=button]')) || !no.test(text(el))) continue;
        const box = popup(el);
        if (box && word.test(text(box) || text(el.getRootNode()))) { el.click(); clicked = true; }
    }
    let hidden = 0;
    for (const el of all) {
        const p = getComputedStyle(el).position;
        const id = (el.id || '') + ' ' + (typeof el.className === 'string' ? el.className : '');
        const named = /cookie|consent|onetrust|didomi|axeptio|cybot/i.test(id) && !['HTML', 'BODY', 'MAIN', 'ARTICLE'].includes(el.tagName)
                      && !el.querySelector('main, article, h1');
        const frame = el.tagName === 'IFRAME' && word.test((el.src || '') + (el.title || ''));
        if (p === 'fixed' || p === 'sticky' || named || frame || el.tagName === 'DIALOG') {
            el.style.setProperty('display', 'none', 'important'); hidden++;
        }
    }
    for (const el of [document.documentElement, document.body]) el.style.setProperty('overflow', 'auto', 'important');
    return hidden;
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
    """데모 영상이 없을 때: 공식 글 페이지를 위에서 아래로 천천히 내리는 화면을 짧은 영상으로 녹화한다."""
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
            for _ in range(3):  # 늦게 뜨는 팝업까지 세 번에 걸쳐 치운다
                pg.evaluate(CONSENT_JS)
                pg.wait_for_timeout(900)
            pg.evaluate(f"() => {{ const f = {CONSENT_JS}; setInterval(f, 250); }}")  # 녹화 중에 떠도 바로 숨김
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
    """대표 이미지를 천천히 확대하는 짧은 영상으로 만든다."""
    frames = CLIP_SECONDS * 30
    vf = ("scale=3840:2160:flags=bicubic,"
          f"zoompan=z='min(zoom+0.0007,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1920x1080:fps=30")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(img), "-vf", vf, "-frames:v", str(frames),
           "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(dest)]
    try:
        ok = subprocess.run(cmd, timeout=180).returncode == 0
    except subprocess.TimeoutExpired:
        return False
    return ok and dest.exists() and _video_ok(dest)


def page_images(url: str) -> list[str]:
    """공식 글 본문에 실린 큰 그림 주소 (로고, 작은 그림, 머리말 제외)."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1440, "height": 900}, user_agent=BROWSER_UA)
            pg.goto(url, wait_until="domcontentloaded", timeout=45_000)
            for _ in range(6):  # 스크롤해야 불러오는 그림까지
                pg.mouse.wheel(0, 900)
                pg.wait_for_timeout(500)
            out = pg.evaluate("""() => [...document.querySelectorAll('article img, main img')].filter(el =>
                el.naturalWidth >= 800 && el.naturalHeight >= 400 && !el.closest('header, nav, footer, aside')
                && !/logo|avatar|icon|author|profile/i.test((el.alt || '') + ' ' + el.className))
                .map(el => el.currentSrc || el.src)""")
            b.close()
        return [u for u in dict.fromkeys(out) if u.startswith("http")]
    except Exception as e:  # 그림을 못 찾아도 다음 방법으로 넘어간다
        print("[그림 탐색 실패]", url, e)
        return []


def image_story(card: dict, key: str, limit: int = 3) -> Path | None:
    """원문 속 공식 그림을 차례로 크게 보여주는 영상. 비율이 다른 그림은 잘리지 않게 흐린 배경 위에 놓는다."""
    from PIL import Image, ImageFilter, ImageOps
    urls = [u for u in [*page_images(card.get("url", "")), card.get("image", "")] if u]
    parts, seen = [], set()
    for i, u in enumerate(dict.fromkeys(urls)):
        src = TMP / f"{key}-pic{i}"
        if len(parts) >= limit or not _download(u, src, 20):
            continue
        try:
            im = Image.open(src).convert("RGB")
        except OSError:  # SVG처럼 열 수 없는 그림
            continue
        look = tuple(ImageOps.fit(im, (8, 8)).convert("L").quantize(8).getdata())
        if im.width < 800 or im.height < 400 or look in seen:
            continue
        seen.add(look)
        if abs(im.width / im.height - 16 / 9) < 0.25:
            page = ImageOps.fit(im, (1920, 1080), Image.LANCZOS)
        else:
            page = ImageOps.fit(im, (320, 180)).filter(ImageFilter.GaussianBlur(10)).resize((1920, 1080), Image.BICUBIC)
            pic = ImageOps.contain(im, (1920, 1080), Image.LANCZOS)
            page.paste(pic, ((1920 - pic.width) // 2, (1080 - pic.height) // 2))
        png, clip = TMP / f"{key}-pic{i}.png", TMP / f"{key}-pic{i}.mp4"
        page.save(png)
        if image_motion_clip(png, clip):
            parts.append(clip)
    if not parts:
        return None
    each = 5 if len(parts) > 1 else CLIP_SECONDS
    names, out = TMP / f"{key}-story.txt", TMP / f"{key}-story.mp4"
    names.write_text("".join(f"file '{p}'\noutpoint {each}\n" for p in parts))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(names), "-an",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out)]
    return out if subprocess.run(cmd).returncode == 0 and _video_ok(out) else None


def scroll_fill(card: dict, key: str) -> Path | None:
    """오늘 쓸 만한 시연 영상이 하나도 없을 때만: 원문 속 공식 그림, 그것도 없으면 공식 글 화면 스크롤."""
    TMP.mkdir(parents=True, exist_ok=True)
    story = image_story(card, key)
    if story:
        print("[공식 그림 영상]", key, card.get("url", "")[:120])
        return story
    clip = TMP / f"{key}-scroll.mp4"
    if page_scroll_clip(card.get("url", ""), clip):
        print("[스크롤 영상]", key, card.get("url", "")[:120])
        return clip
    return None


def prepare_videos(card: dict, key: str, limit: int = 2) -> list[Path]:
    """소식에 쓸 실제 시연 영상을 최대 limit개 받는다. 없으면 빈 목록."""
    TMP.mkdir(parents=True, exist_ok=True)
    urls = list(card.get("videos") or [])
    if not urls and card.get("url"):
        urls = find_page_videos(card["url"])
    out: list[Path] = []
    for n, vurl in enumerate(urls[:6]):
        if len(out) >= limit:
            break
        clip = TMP / f"{key}-master{n}.mp4"
        if not _blocked(vurl) and _master(vurl, clip) and _video_ok(clip):
            print("[영상]", key, vurl[:120])
            out.append(clip)
    return out


if __name__ == "__main__":  # 영상 확인용: python -m pipeline.media URL
    import sys
    print(json.dumps(_probe_one(sys.argv[1])))
