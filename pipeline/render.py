"""인스타 캐러셀(1080x1350)과 릴스(1080x1920) 렌더링. 하루에 소식 하나를 깊게 다룬다.
표지(시연 영상 전체 화면) → 시연 → 전과 후 → 동작 방식 → 추가 시연 → 수치와 눈여겨볼 점 → 다른 소식, 팔로우
시연 화면이 주인공이고, 글자는 그 위나 아래에 얹는다. 영상 장은 mp4, 글 장은 jpg로 저장한다."""
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from .common import ROOT, WEEKDAYS_KO
from .footage import best_window, framing, overlap, probe, scan
from .media import TMP
from .sources import source_label

W, H = 1080, 1350
RW, RH = 1080, 1920
PAD = 72
BLACK = (11, 11, 13)
WHITE = (250, 250, 248)
SOFT = (226, 226, 230)
GRAY = (160, 160, 168)
PANEL = (28, 28, 33)
ACCENT = (214, 255, 63)          # 라임

FONT_DIR = ROOT / "fonts"


def F(weight: str, size: int) -> ImageFont.FreeTypeFont:
    p = FONT_DIR / f"Pretendard-{weight}.otf"
    if p.exists():
        return ImageFont.truetype(str(p), size)
    return ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", size, index=1)


# ---------- 텍스트 유틸 ----------
def wrap(d, text, font, max_w):
    lines = []
    for para in str(text).split("\n"):
        cur = ""
        for word in para.split(" "):
            t = (cur + " " + word).strip()
            if d.textlength(t, font=font) <= max_w:
                cur = t
                continue
            if cur:
                lines.append(cur)
            cur = ""
            for ch in word:
                if d.textlength(cur + ch, font=font) <= max_w:
                    cur += ch
                else:
                    lines.append(cur)
                    cur = ch
        lines.append(cur)
    return [l for l in lines if l]


def block(d, xy, text, font, fill, max_w, lh=1.3, max_lines=None, track=0):
    x, y = xy
    lines = wrap(d, text, font, max_w)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" ,.") + "…"
    for ln in lines:
        d.text((x, y), ln, font=font, fill=fill)
        y += int(font.size * lh)
    return y


def spaced(d, xy, text, font, fill, gap):
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += d.textlength(ch, font=font) + gap
    return x


def spaced_len(d, text, font, gap):
    return sum(d.textlength(ch, font=font) + gap for ch in text) - gap


def balance(d, text, font, max_w):
    """줄 수는 그대로 두고 폭을 좁혀, 마지막 줄에 한 단어만 남지 않게 고르게 나눈다."""
    lines = wrap(d, text, font, max_w)
    if len(lines) < 2:
        return lines
    w = max_w
    while w > max_w * 0.5:
        t = wrap(d, text, font, w - 20)
        if len(t) != len(lines):
            break
        lines, w = t, w - 20
    return lines


def fit(d, text, weight, sizes, max_w, max_lines):
    """줄 수 안에 들어가는 가장 큰 글자 크기와 줄 나눔."""
    for size in sizes:
        f = F(weight, size)
        lines = balance(d, text, f, max_w)
        if len(lines) <= max_lines:
            return f, lines
    lines = wrap(d, text, f, max_w)[:max_lines]
    lines[-1] = lines[-1].rstrip(" ,.") + "…"
    return f, lines


def put(d, x, y, lines, font, fill, lh=1.2):
    for ln in lines:
        d.text((x, y), ln, font=font, fill=fill)
        y += int(font.size * lh)
    return y


def pill(d, x, y, text, font, bg=ACCENT, fg=BLACK, px=24, h=None):
    h = h or int(font.size * 1.75)
    w = d.textlength(text, font=font) + px * 2
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg)
    d.text((x + px, y + h / 2), text, font=font, fill=fg, anchor="lm")
    return x + w


def shade(img, y0, y1, a0, a1):
    """세로로 짙어지거나 옅어지는 검은 막. 영상 위 글자가 읽히게 한다."""
    ramp = Image.new("L", (1, max(1, y1 - y0)))
    n = ramp.height
    ramp.putdata([int(a0 + (a1 - a0) * k / n) for k in range(n)])
    ramp = ramp.resize((img.width, n))
    img.alpha_composite(Image.merge("RGBA", (*[Image.new("L", ramp.size, 6)] * 3, ramp)), (0, y0))


def layer(size):
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def brand_bar(d, cfg, right: str, y=PAD, width=W):
    spaced(d, (PAD, y), cfg["brand"].upper(), F("Bold", 28), WHITE, 6)
    f = F("SemiBold", 28)
    d.text((width - PAD, y), right, font=f, fill=WHITE, anchor="ra")


# ---------- 영상 합성 ----------
class Clip:
    """원본 시연 영상 하나와, 그 안에서 고른 구간과 구도."""

    def __init__(self, path: Path, whole: bool = False):
        self.path = path
        self.w, self.h, self.dur = probe(path)
        self.frames = scan(path)
        self.whole = whole          # 글 화면 스크롤처럼 자르면 안 되는 영상

    def pick(self, seconds, avoid=None) -> dict:
        win = best_window(self.frames, seconds, avoid)
        look = {"mode": "wide", "cx": 0.5} if self.whole else framing(self.frames, win, self.w, self.h)
        return {"clip": self, "win": win, **look}


def _even(n) -> int:
    return int(n) // 2 * 2


def compose(shot: dict, size, box, overlays, dur: float, out: Path, feather=0) -> bool:
    """흐린 배경 위에 시연 영상을 box=(x, y, w, h)에 놓고 글자 층을 얹는다.
    overlays: [(RGBA 이미지, 시작 초, 끝 초)]"""
    c, (sw, sh) = shot["clip"], size
    x, y, bw, bh = (_even(v) for v in box)
    cw, ch = min(c.w, c.h * bw / bh), min(c.h, c.w * bh / bw)
    cx = max(0, min(c.w - cw, shot["cx"] * c.w - cw / 2))
    key = out.stem
    start, length = shot["win"]
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    seg = TMP / f"{key}-seg.mp4"     # 구간을 먼저 잘라야 짧은 영상을 매끄럽게 반복할 수 있다
    cut = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(c.path), "-t", f"{length:.2f}",
           "-an", "-vf", "fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(seg)]
    if subprocess.run(cut).returncode:
        return False
    cmd += ["-stream_loop", "-1", "-i", str(seg)]
    fill = (bw, bh) == (_even(sw), _even(sh))
    g = (f"[0:v]crop={_even(cw)}:{_even(ch)}:{int(cx)}:{int((c.h - ch) / 2)},scale={bw}:{bh}:flags=lanczos,setsar=1[fg0];")
    if fill:
        g += "[fg0]null[base];"
    else:
        g = "[0:v]split[a][b];" + g.replace("[0:v]", "[b]", 1)
        g += (f"[a]scale={_even(sw / 6)}:{_even(sh / 6)}:force_original_aspect_ratio=increase,"
              f"crop={_even(sw / 6)}:{_even(sh / 6)},gblur=sigma=9,eq=brightness=-0.16:saturation=0.8,"
              f"scale={sw}:{sh}:flags=bicubic,setsar=1[bg];")
        if feather:
            mask = Image.new("L", (bw, bh), 255)
            md = ImageDraw.Draw(mask)
            for k in range(feather):
                v = int(255 * k / feather)
                md.line((0, bh - 1 - k, bw, bh - 1 - k), fill=v)
                if y > 0:
                    md.line((0, k, bw, k), fill=v)
            mp = TMP / f"{key}-mask.png"
            mask.save(mp)
            cmd += ["-loop", "1", "-i", str(mp)]
            g += "[1:v]format=gray[mk];[fg0]format=rgba[fr];[fr][mk]alphamerge[fg];"
        else:
            g += "[fg0]null[fg];"
        g += f"[bg][fg]overlay={x}:{y}[base];"
    idx = 2 if (feather and not fill) else 1
    last = "base"
    for k, (im, t0, t1) in enumerate(overlays):
        op = TMP / f"{key}-ov{k}.png"
        im.save(op)
        cmd += ["-loop", "1", "-i", str(op)]
        when = "" if t0 <= 0 and t1 >= dur else f":enable='between(t,{t0},{t1 - 0.001})'"
        g += f"[{last}][{idx}:v]overlay=0:0{when}[o{k}];"
        last, idx = f"o{k}", idx + 1
    cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-filter_complex", g + f"[{last}]format=yuv420p[out]",
            "-map", "[out]", "-map", f"{idx}:a", "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(out)]
    return subprocess.run(cmd).returncode == 0 and out.exists()


def still(shot: dict, name: str, at: float = 0.5) -> Image.Image | None:
    png = TMP / f"{name}-still.png"
    t = shot["win"][0] + shot["win"][1] * at
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(shot["clip"].path),
                    "-frames:v", "1", str(png)])
    return Image.open(png).convert("RGB") if png.exists() else None


def area(shot: dict, sw: int, top: int, tall_h: int) -> tuple:
    """구도에 맞는 영상 자리. 어떤 구도든 화면 폭을 꽉 채운다."""
    if shot["mode"] == "tall":
        return 0, 0, sw, tall_h
    if shot["mode"] == "square":
        return 0, top - 60, sw, sw
    c = shot["clip"]
    return 0, top, sw, min(sw, int(sw * c.h / c.w))


# ---------- 1장: 표지 ----------
def render_cover(post: dict, cfg: dict, card: dict, shot: dict, out: Path) -> bool:
    dt = post["dt"]
    img, d = layer((W, H))
    shade(img, 0, 260, 190, 0)
    shade(img, 560, 900, 0, 215)
    shade(img, 900, H, 215, 250)
    brand_bar(d, cfg, f"{dt.month}.{dt.day} {WEEKDAYS_KO[dt.weekday()]}")
    f, lines = fit(d, card["cover_hook"], "ExtraBold", (112, 104, 96, 88, 80), W - PAD * 2, 3)
    y = H - PAD - 64 - 40 - int(f.size * 1.16) * len(lines)
    pill(d, PAD, y - 84, card["category"], F("Bold", 32))
    put(d, PAD, y, lines, f, WHITE, 1.16)
    d.text((PAD, H - PAD), f"{card['product']}  |  {card['source']}", font=F("Medium", 32), fill=SOFT, anchor="ls")
    d.text((W - PAD, H - PAD), "넘겨보기  →", font=F("Bold", 32), fill=ACCENT, anchor="rs")
    return compose(shot, (W, H), area(shot, W, 170, H), [(img, 0, 99)], min(6, max(4, shot["win"][1])), out,
                   feather=90 if shot["mode"] == "square" else 0)


# ---------- 시연 장 ----------
def render_demo(cfg: dict, card: dict, shot: dict, out: Path, title: str, body: str) -> bool:
    img, d = layer((W, H))
    shade(img, 0, 220, 170, 0)
    shade(img, 760, 980, 0, 235)
    shade(img, 980, H, 235, 252)
    brand_bar(d, cfg, card["product"])
    f, lines = fit(d, body, "SemiBold", (50, 46, 42, 38), W - PAD * 2, 4)
    y = H - PAD - 52 - int(f.size * 1.42) * len(lines)
    d.text((PAD, y - 62), title, font=F("Bold", 36), fill=ACCENT)
    put(d, PAD, y, lines, f, WHITE, 1.42)
    d.text((PAD, H - PAD + 8), "영상 출처: " + source_label(card), font=F("Medium", 26), fill=GRAY, anchor="ls")
    return compose(shot, (W, H), area(shot, W, 230, H), [(img, 0, 99)], max(3.5, shot["win"][1]), out,
                   feather=90 if shot["mode"] == "square" else 0)


# ---------- 글 장 ----------
def page(cfg: dict, right: str, back: Image.Image | None = None):
    img = Image.new("RGB", (W, H), BLACK)
    if back is not None:             # 시연 장면을 아주 흐리게 깔아 장마다 이어지는 느낌을 준다
        b = ImageOps.fit(back, (W // 6, H // 6)).filter(ImageFilter.GaussianBlur(14)).resize((W, H), Image.BICUBIC)
        img = Image.blend(img, ImageEnhance.Color(b).enhance(0.9), 0.24)
    d = ImageDraw.Draw(img)
    brand_bar(d, cfg, right)
    return img, d


def render_change(cfg, card, back):
    img, d = page(cfg, card["product"], back)
    d.text((PAD, 170), "뭐가 달라졌나", font=F("ExtraBold", 76), fill=WHITE)
    for y, h, lab, text, bg, fg, lc in (
            (320, 370, "전에는", card["before"], PANEL, SOFT, GRAY),
            (770, 470, "이제는", card["after"], ACCENT, BLACK, BLACK)):
        d.rounded_rectangle((PAD, y, W - PAD, y + h), radius=36, fill=bg)
        d.text((PAD + 48, y + 44), lab, font=F("Bold", 36), fill=lc)
        big = (68, 62, 56, 50, 46) if lab == "이제는" else (54, 50, 46, 42)
        f, lines = fit(d, text, "ExtraBold" if lab == "이제는" else "SemiBold", big, W - PAD * 2 - 96, 4)
        block_h = int(f.size * 1.32) * len(lines)
        put(d, PAD + 48, y + 104 + (h - 104 - 40 - block_h) // 2, lines, f, fg, 1.32)
    cx = W // 2
    d.polygon([(cx - 28, 714), (cx + 28, 714), (cx, 746)], fill=ACCENT)
    return img


def render_steps(cfg, card, back):
    img, d = page(cfg, card["product"], back)
    d.text((PAD, 170), "어떻게 되는 걸까", font=F("ExtraBold", 76), fill=WHITE)
    y, gap = 330, 300
    d.line((PAD + 44, y + 60, PAD + 44, y + gap * 2 + 40), fill=(70, 70, 78), width=4)
    for i, s in enumerate(card["steps"], 1):
        d.ellipse((PAD, y, PAD + 88, y + 88), fill=ACCENT)
        d.text((PAD + 44, y + 44), str(i), font=F("ExtraBold", 48), fill=BLACK, anchor="mm")
        f, lines = fit(d, s, "SemiBold", (54, 50, 46, 42), W - PAD * 2 - 130, 3)
        put(d, PAD + 130, y + 10, lines, f, WHITE, 1.36)
        y += gap
    return img


def render_point(cfg, card, back, top=260):
    """수치가 있으면 숫자를 가장 크게, 없으면 눈여겨볼 점을 크게. 글이 길어 아래 상자에 닿으면 숫자를 줄여 다시 그린다."""
    img, d = page(cfg, card["product"], back)
    n = card.get("number")
    floor = H - PAD
    if card.get("access"):
        f, lines = fit(d, card["access"], "Bold", (44, 40, 36), W - PAD * 2 - 96, 2)
        floor = H - PAD - 120 - int(f.size * 1.35) * len(lines)
        d.rounded_rectangle((PAD, floor, W - PAD, H - PAD), radius=32, fill=PANEL)
        d.text((PAD + 48, floor + 34), "지금 볼 수 있는 곳", font=F("Bold", 30), fill=GRAY)
        put(d, PAD + 48, floor + 82, lines, f, WHITE, 1.35)
    y = 180
    if n:
        d.text((PAD, 180), "숫자로 보면", font=F("Bold", 40), fill=ACCENT)
        f, lines = fit(d, n["value"], "Black", range(top, 90, -20), W - PAD * 2, 1)
        d.text((PAD - 6, 250), lines[0], font=f, fill=ACCENT)
        fl, ll = fit(d, n["label"], "Bold", (54, 48, 44), W - PAD * 2, 2)
        y = put(d, PAD, 250 + int(f.size * 1.25), ll, fl, WHITE, 1.35) + 50
        d.rectangle((PAD, y, W - PAD, y + 2), fill=(80, 80, 88))
        y += 50
    if card.get("notable"):
        d.text((PAD, y), "눈여겨볼 점", font=F("Bold", 40), fill=ACCENT)
        f, lines = fit(d, card["notable"], "SemiBold" if n else "ExtraBold",
                       (48, 44, 40) if n else (76, 68, 60, 54), W - PAD * 2, 4 if n else 6)
        y = put(d, PAD, y + 72, lines, f, WHITE, 1.4)
        if n and y > floor - 50 and top > 110:
            return render_point(cfg, card, back, top - 20)
    return img


def render_end(cfg, card, briefs):
    img, d = page(cfg, "")
    if briefs:
        d.text((PAD, 170), "이번 주 다른 소식", font=F("ExtraBold", 68), fill=WHITE)
        y = 310
        for b in briefs[:3]:
            d.text((PAD, y), b["product"], font=F("Bold", 38), fill=ACCENT)
            f, lines = fit(d, b["brief"], "SemiBold", (46, 42, 38), W - PAD * 2, 1)
            put(d, PAD, y + 56, lines, f, WHITE)
            y += 166
    else:
        f, lines = fit(d, card.get("question") or "여러분은 어떻게 보세요?", "ExtraBold", (92, 84, 76, 68), W - PAD * 2, 4)
        d.text((PAD, 220), "댓글로 알려주세요", font=F("Bold", 40), fill=ACCENT)
        put(d, PAD, 300, lines, f, WHITE, 1.24)
    y0 = 860
    d.rounded_rectangle((PAD, y0, W - PAD, H - PAD), radius=40, fill=ACCENT)
    d.text((PAD + 52, y0 + 56), "이 소식이 궁금할 친구에게", font=F("Bold", 42), fill=BLACK)
    d.text((PAD + 52, y0 + 112), "지금 보내주세요", font=F("ExtraBold", 78), fill=BLACK)
    d.text((PAD + 52, H - PAD - 96), "매일 아침 새 AI 하나", font=F("SemiBold", 34), fill=(50, 58, 12))
    d.text((W - PAD - 52, H - PAD - 98), "@" + cfg.get("instagram_handle", ""), font=F("ExtraBold", 38), fill=BLACK, anchor="ra")
    return img


# ---------- 릴스 ----------
# 인스타 화면의 위쪽 표시줄, 아래쪽 캡션, 오른쪽 버튼에 가리지 않는 글자 자리
SAFE_TOP, SAFE_BOTTOM, SAFE_W = 250, 1500, RW - PAD - 150


def render_reel(cfg: dict, card: dict, shot: dict, out: Path) -> bool:
    """처음부터 결과 화면을 크게 보여주고, 아래 자막만 전 → 후 → 수치 순으로 바꾼다. 영상만 봐도 내용이 끝난다."""
    n = card.get("number")
    last = n["label"] if n else (card.get("notable") or card["body"])
    beats = [("", card["body"], 0, 3.2), ("전에는", card["before"], 3.2, 6.4),
             ("이제는", card["after"], 6.4, 10.2), ("숫자로 보면" if n else "눈여겨볼 점", last, 10.2, 14)]
    base, d = layer((RW, RH))
    shade(base, 0, 460, 225, 195)
    shade(base, 460, 760, 195, 0)
    shade(base, 960, 1260, 0, 225)
    shade(base, 1260, RH, 225, 250)
    spaced(d, (PAD, SAFE_TOP - 70), cfg["brand"].upper(), F("Bold", 28), WHITE, 6)
    f, lines = fit(d, card["cover_hook"], "ExtraBold", (108, 100, 92, 84, 76), RW - PAD * 2, 2)
    put(d, PAD, SAFE_TOP, lines, f, WHITE, 1.16)
    overlays = [(base, 0, 99)]
    for lab, text, t0, t1 in beats:
        im, dd = layer((RW, RH))
        f, lines = fit(dd, text, "Bold", (60, 56, 52, 48, 44), SAFE_W, 3)
        y = SAFE_BOTTOM - int(f.size * 1.36) * 3
        if lab:
            pill(dd, PAD, y - 84, lab, F("Bold", 34), bg=ACCENT if lab != "전에는" else (70, 70, 78),
                 fg=BLACK if lab != "전에는" else WHITE)
        if n and t1 >= 14:
            fv, lv = fit(dd, n["value"], "Black", (150, 130, 110, 90), SAFE_W, 1)
            put(dd, PAD, y - 6, lv, fv, ACCENT)
            f, lines = fit(dd, text, "Bold", (48, 44, 40), SAFE_W, 1)
            y = SAFE_BOTTOM - 62
        put(dd, PAD, y, lines, f, WHITE, 1.36)
        if t1 >= 14:
            dd.text((PAD, SAFE_BOTTOM + 34), "매일 아침 새 AI 하나, @" + cfg.get("instagram_handle", ""),
                    font=F("Bold", 34), fill=ACCENT)
        else:
            dd.text((PAD, SAFE_BOTTOM + 34), f"{card['product']}  |  {card['source']}", font=F("Medium", 32), fill=GRAY)
        overlays.append((im, t0, t1))
    if shot["mode"] == "tall":
        # 화질이 충분하면 세로 화면을 꽉 채우고, 아니면 4:5로 키워 위아래를 자연스럽게 잇는다
        box = (0, 0, RW, RH) if shot["clip"].h >= 1000 else (0, 200, RW, 1350)
    elif shot["mode"] == "square":
        box = (0, 340, RW, RW)
    else:
        c = shot["clip"]
        bh = min(RW, int(RW * c.h / c.w))
        box = (0, 556 + max(0, (608 - bh) // 2), RW, bh)
    return compose(shot, (RW, RH), box, overlays, 14, out, feather=0 if shot["mode"] == "wide" else 130)


# ---------- 전체 ----------
def render_post(post: dict, cfg: dict, out_dir: Path, clips: list[Path], whole: bool = False) -> list[str]:
    """캐러셀과 릴스를 만들고 docs 기준 상대 경로 목록을 돌려준다. 릴스 경로는 post['reel']에 넣는다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    card, pid = post["cards"][0], post["id"]
    srcs = [Clip(p, whole) for p in clips]
    main = srcs[0]
    cover, demo = main.pick(6), main.pick(8)
    paths: list[str] = []

    def video(tag: str, ok) -> None:
        out = out_dir / f"{pid}-{tag}.mp4"
        if not ok(out):
            raise RuntimeError(f"영상 만들기 실패: {out.name}")
        paths.append(f"cards/{out.name}")

    def image(tag: str, img: Image.Image) -> None:
        out = out_dir / f"{pid}-{tag}.jpg"
        img.save(out, "JPEG", quality=93)
        paths.append(f"cards/{out.name}")

    back = still(demo, pid)
    video("0", lambda o: render_cover(post, cfg, card, cover, o))
    video("1", lambda o: render_demo(cfg, card, demo, o, card["headline"], card["body"]))
    image("2", render_change(cfg, card, back))
    if len(card.get("steps") or []) == 3:
        image("3", render_steps(cfg, card, back))
    # 추가 시연: 다른 영상이 있으면 그것을, 없으면 같은 영상의 겹치지 않는 구간을 쓴다
    extra = srcs[1].pick(8) if len(srcs) > 1 else main.pick(7, demo["win"])
    if len(srcs) > 1 or (not whole and extra["win"][1] >= 4 and overlap(extra["win"], demo["win"]) < 0.25):
        video("4", lambda o: render_demo(cfg, card, extra, o, "다른 장면도 볼까요", card["after"]))
    if card.get("number") or card.get("notable"):
        image("5", render_point(cfg, card, back))
    image("6", render_end(cfg, card, post.get("briefs") or []))

    if cfg.get("reels", True):
        reel = out_dir / f"{pid}-reel.mp4"
        if render_reel(cfg, card, main.pick(14), reel):
            post["reel"], post["reel_card"] = f"cards/{reel.name}", 0
    return paths
