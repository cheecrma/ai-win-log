"""인스타 캐러셀 슬라이드(1080x1350) 렌더링.
- 1장: 날짜 표지 (2026년 12월 17일 오전 정리)
- 2장~: 위 공식 미디어(브라우저 창 프레임 + 출처) / 아래 번호, 제목, 대화체 설명
영상이 있는 장은 mp4, 나머지는 jpg로 저장한다."""
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .common import ROOT, WEEKDAYS_KO
from .media import TMP

W, H = 1080, 1350
PAD = 72
BLACK = (11, 11, 13)
WHITE = (250, 250, 248)
GRAY = (150, 150, 158)
DIM = (70, 70, 78)
ACCENT = (214, 255, 63)          # 라임
TOP_A, TOP_B = (232, 235, 241), (200, 209, 222)

SPLIT = 760                       # 위 미디어 영역 / 아래 텍스트 영역 경계
WIN = (44, 64, W - 44, 676)       # 브라우저 창
BAR = 54                          # 창 제목 표시줄 높이
MEDIA = (WIN[0], WIN[1] + BAR, WIN[2], WIN[3])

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


def gradient(size, a, b):
    g = Image.linear_gradient("L").resize(size)
    return Image.composite(Image.new("RGB", size, b), Image.new("RGB", size, a), g)


# ---------- 1장: 표지 (오늘의 대표 소식을 크게, 날짜는 작게) ----------
def render_cover(post: dict, cfg: dict) -> Image.Image:
    dt = post["dt"]
    img = Image.new("RGB", (W, H), BLACK)
    d = ImageDraw.Draw(img)

    brand = cfg["brand"].upper()
    spaced(d, (PAD, PAD), brand, F("Bold", 28), WHITE, 6)
    ampm = "" if cfg.get("daily") else (" 오전" if post["slot"] == "아침" else " 오후")
    tag = f"{dt.month}.{dt.day} {WEEKDAYS_KO[dt.weekday()]}{ampm}"
    f_tag = F("SemiBold", 28)
    tw = d.textlength(tag, font=f_tag)
    d.rounded_rectangle((W - PAD - tw - 44, PAD - 8, W - PAD, PAD + 40), radius=24, outline=ACCENT, width=2)
    d.text((W - PAD - tw - 22, PAD - 2), tag, font=f_tag, fill=ACCENT)

    # 훅: 오늘 가장 앞선 소식의 한 줄을 크게 (피드에서 스크롤을 멈추게)
    n = len(post["cards"])
    d.text((PAD, 156), f"오늘의 AI {n}가지, 넘겨서 확인하세요" if cfg.get("daily") else f"오늘 새로 나온 AI {n}가지",
           font=F("Bold", 36), fill=ACCENT)
    first = post["cards"][0] if post["cards"] else {"headline": "", "product": "", "source": ""}
    hero = post.get("cover_hook") or first["headline"]
    for size in (96, 88, 80, 72):
        f_hero = F("ExtraBold", size)
        if len(wrap(d, hero, f_hero, W - PAD * 2)) <= 2:
            break
    y = block(d, (PAD, 214), hero, f_hero, WHITE, W - PAD * 2, 1.14, 2)
    sub_t = first["product"] + (f"  |  {first['source']}" if first.get("source") else "")
    d.text((PAD, y + 14), sub_t, font=F("Medium", 32), fill=GRAY)
    d.rectangle((PAD, 560, PAD + 120, 568), fill=ACCENT)

    # 오늘 다룬 항목: 개수(3~9개)에 따라 줄 높이와 형태를 바꿔 표지 안에 딱 맞춘다
    top, bottom = 610, H - PAD - 60
    n = len(post["cards"])
    if n <= 5:
        y = top + 10
        f_no, f_prod, f_title = F("Bold", 30), F("Bold", 40), F("Medium", 30)
        for i, c in enumerate(post["cards"], 1):
            d.text((PAD, y + 6), f"{i:02d}", font=f_no, fill=ACCENT)
            d.text((PAD + 70, y), c["product"], font=f_prod, fill=WHITE)
            y2 = block(d, (PAD + 70, y + 54), c["headline"], f_title, GRAY, W - PAD * 2 - 70, 1.25, 1)
            y = y2 + 26
            if i < n:
                d.line((PAD + 70, y - 14, W - PAD, y - 14), fill=(38, 38, 44), width=2)
    else:
        row = (bottom - top) // n                      # 6개 약 98px, 9개 약 65px
        s_prod = min(36, int(row * 0.46))
        f_no, f_prod, f_title = F("Bold", int(s_prod * 0.8)), F("Bold", s_prod), F("Medium", int(s_prod * 0.8))
        x_prod = PAD + 64
        for i, c in enumerate(post["cards"], 1):
            y = top + (i - 1) * row
            cy = y + (row - s_prod) // 2
            d.text((PAD, cy + 4), f"{i:02d}", font=f_no, fill=ACCENT)
            prod = c["product"]
            d.text((x_prod, cy), prod, font=f_prod, fill=WHITE)
            x_t = x_prod + d.textlength(prod, font=f_prod) + 22
            room = W - PAD - x_t
            title = c["headline"]
            if room > 80:
                while title and d.textlength(title, font=f_title) > room:
                    title = title[:-2] + "…" if len(title) > 2 else ""
                d.text((x_t, cy + int(s_prod * 0.14)), title, font=f_title, fill=GRAY)
            if i < n:
                d.line((x_prod, y + row - 1, W - PAD, y + row - 1), fill=(38, 38, 44), width=2)

    d.text((PAD, H - PAD - 34), "@" + cfg.get("instagram_handle", ""), font=F("Bold", 32), fill=WHITE)
    f_tl = F("Medium", 26)
    tl = cfg.get("tagline", "")
    d.text((W - PAD - d.textlength(tl, font=f_tl), H - PAD - 30), tl, font=f_tl, fill=GRAY)
    return img


# ---------- 마지막 장: 팔로우 안내 ----------
def render_follow(cfg: dict) -> Image.Image:
    img = Image.new("RGB", (W, H), BLACK)
    d = ImageDraw.Draw(img)
    brand = cfg["brand"].upper()
    spaced(d, (PAD, PAD), brand, F("Bold", 28), WHITE, 6)

    d.text((PAD, 250), "놓치기 쉬운 새 AI,", font=F("ExtraBold", 84), fill=WHITE)
    d.text((PAD, 350), "매일 골라 드려요", font=F("ExtraBold", 84), fill=ACCENT)
    d.rectangle((PAD, 490, PAD + 120, 498), fill=ACCENT)

    first_row = (("01", "매일 아침 한 번", "그날 가장 볼 만한 새 AI만 골라요") if cfg.get("daily")
                 else ("01", "오전, 오후 하루 두 번", "공식 발표에서 새 기술만 골라요"))
    rows = [first_row,
            ("02", "실제 데모 영상과 쉬운 설명", "무엇이고 어떻게 되는지 풀어줘요"),
            ("03", "원문 링크는 댓글에", "더 알고 싶으면 바로 확인해요")]
    y = 560
    for no, t1, t2 in rows:
        d.text((PAD, y + 6), no, font=F("Bold", 30), fill=ACCENT)
        d.text((PAD + 70, y), t1, font=F("Bold", 42), fill=WHITE)
        d.text((PAD + 70, y + 56), t2, font=F("Medium", 32), fill=GRAY)
        y += 140

    handle = "@" + cfg.get("instagram_handle", "")
    f_b = F("ExtraBold", 46)
    label = f"팔로우  {handle}"
    bw = d.textlength(label, font=f_b) + 96
    by = H - PAD - 150
    d.rounded_rectangle((PAD, by, PAD + bw, by + 100), radius=50, fill=ACCENT)
    d.text((PAD + 48, by + 22), label, font=f_b, fill=BLACK)
    f_tl = F("Medium", 26)
    tl = cfg.get("tagline", "")
    d.text((W - PAD - d.textlength(tl, font=f_tl), H - PAD - 30), tl, font=f_tl, fill=GRAY)
    return img


# ---------- 2장~: 본문 ----------
def _frame(card: dict, media_img: Image.Image | None) -> Image.Image:
    img = Image.new("RGB", (W, H), BLACK)
    img.paste(gradient((W, SPLIT), TOP_A, TOP_B), (0, 0))

    # 창 그림자
    sh = Image.new("L", (W, SPLIT), 0)
    ImageDraw.Draw(sh).rounded_rectangle((WIN[0] + 4, WIN[1] + 14, WIN[2] - 4, WIN[3] + 14), radius=18, fill=90)
    sh = sh.filter(ImageFilter.GaussianBlur(18))
    img.paste((40, 48, 64), (0, 0), sh)

    d = ImageDraw.Draw(img)
    d.rounded_rectangle(WIN, radius=18, fill=(20, 20, 24))
    d.rounded_rectangle((WIN[0], WIN[1], WIN[2], WIN[1] + BAR + 18), radius=18, fill=(246, 246, 248))
    d.rectangle((WIN[0], WIN[1] + BAR, WIN[2], WIN[1] + BAR + 18), fill=(20, 20, 24))
    for k, col in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        cx = WIN[0] + 30 + k * 26
        d.ellipse((cx - 8, WIN[1] + 19, cx + 8, WIN[1] + 35), fill=col)
    f_lab = F("Bold", 28)
    lab = card.get("media_label") or card["product"]
    d.text(((W - d.textlength(lab, font=f_lab)) / 2, WIN[1] + 11), lab, font=f_lab, fill=(30, 30, 34))

    if media_img is not None:
        mw, mh = MEDIA[2] - MEDIA[0], MEDIA[3] - MEDIA[1]
        fit = ImageOps.fit(media_img.convert("RGB"), (mw, mh), Image.LANCZOS, centering=(0.5, 0.3))
        mask = Image.new("L", (mw, mh), 255)
        ImageDraw.Draw(mask).rounded_rectangle((0, -20, mw, mh), radius=18, fill=255)
        img.paste(fit, (MEDIA[0], MEDIA[1]), mask)
    else:
        f_p = F("Black", 76)
        t = card["product"]
        d.text(((W - d.textlength(t, font=f_p)) / 2, (MEDIA[1] + MEDIA[3]) / 2 - 50), t, font=f_p, fill=ACCENT)

    f_cr = F("Medium", 24)
    cr = card.get("credit") or f"© {card['source']} 공식 발표"
    d.text((W - 48 - d.textlength(cr, font=f_cr), WIN[3] + 26), cr, font=f_cr, fill=(70, 76, 90))
    return img


def _text_panel(img: Image.Image, card: dict, idx: int, cfg: dict) -> None:
    d = ImageDraw.Draw(img)
    y = SPLIT + 50
    d.ellipse((PAD, y, PAD + 60, y + 60), fill=(36, 36, 42))
    f_n = F("Bold", 34)
    n = str(idx)
    d.text((PAD + 30 - d.textlength(n, font=f_n) / 2, y + 9), n, font=f_n, fill=WHITE)

    y = block(d, (PAD, y + 90), card["headline"], F("ExtraBold", 66), WHITE, W - PAD * 2, 1.18, 2) + 26
    # 문장마다 줄을 바꿔 읽기 쉽게, 영역에 맞을 때까지 글자 크기를 줄인다
    body = re.sub(r"(?<=[.!?…])\s+", "\n", str(card["body"]).strip())
    bottom = H - PAD - 60
    for size, lh in ((38, 1.5), (35, 1.5), (33, 1.5), (31, 1.45), (29, 1.45), (27, 1.4)):
        f_body = F("Medium", size)
        n = len(wrap(d, body, f_body, W - PAD * 2))
        if y + n * int(size * lh) <= bottom:
            break
    max_lines = max(1, (bottom - y) // int(size * lh))
    block(d, (PAD, y), body, f_body, (226, 226, 230), W - PAD * 2, lh, max_lines)

    f_w = F("Bold", 24)
    brand = cfg["brand"].upper()
    spaced(d, (W - PAD - spaced_len(d, brand, f_w, 4), H - PAD - 24), brand, f_w, DIM, 4)
    if cfg.get("explain_slides", True) and has_explain(card):
        d.text((PAD, H - PAD - 30), "넘겨서 원리 보기  →", font=F("Bold", 30), fill=ACCENT)


EXPLAIN = (("what", "무엇이 새롭나"), ("how", "어떻게 동작하나"), ("why", "눈여겨볼 점"))


def has_explain(card: dict) -> bool:
    return sum(1 for k, _ in EXPLAIN if str(card.get(k, "")).strip()) >= 2


def render_explain(card: dict, idx: int, total: int, cfg: dict, still: Image.Image | None) -> Image.Image:
    """영상 장 바로 뒤에 붙는 설명 장: 무엇이 새롭나, 어떻게 동작하나, 눈여겨볼 점."""
    img = Image.new("RGB", (W, H), BLACK)
    d = ImageDraw.Draw(img)
    spaced(d, (PAD, PAD), cfg["brand"].upper(), F("Bold", 28), WHITE, 6)
    f_pg = F("SemiBold", 28)
    pg = f"{idx} / {total}"
    d.text((W - PAD - d.textlength(pg, font=f_pg), PAD), pg, font=f_pg, fill=GRAY)

    # 위: 영상 한 장면을 작게 + 제품명, 제목
    y = 150
    if still is not None:
        th = ImageOps.fit(still.convert("RGB"), (240, 135), Image.LANCZOS, centering=(0.5, 0.4))
        m = Image.new("L", th.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, *th.size), radius=14, fill=255)
        img.paste(th, (W - PAD - 240, y), m)
        tw = W - PAD * 2 - 270
    else:
        tw = W - PAD * 2
    d.text((PAD, y), card["product"], font=F("Bold", 34), fill=ACCENT)
    yb = block(d, (PAD, y + 50), card["headline"], F("ExtraBold", 54), WHITE, tw, 1.18, 2)
    y = max(yb, y + 150) + 30
    d.rectangle((PAD, y, W - PAD, y + 2), fill=(38, 38, 44))
    y += 44

    # 아래: 세 단락. 영역에 맞을 때까지 글자 크기를 줄인다
    parts = [(lab, str(card.get(k, "")).strip()) for k, lab in EXPLAIN if str(card.get(k, "")).strip()]
    bottom = H - PAD - 60
    for size, lh in ((40, 1.5), (38, 1.5), (36, 1.5), (34, 1.48), (32, 1.45), (30, 1.42), (28, 1.4)):
        f_t = F("Medium", size)
        need = sum(58 + len(wrap(d, re.sub(r"(?<=[.!?…])\s+", "\n", t), f_t, W - PAD * 2)) * int(size * lh) + 40
                   for _, t in parts)
        if y + need <= bottom:
            break
    f_lab = F("Bold", 28)
    for lab, t in parts:
        lw = d.textlength(lab, font=f_lab)
        d.rounded_rectangle((PAD, y, PAD + lw + 36, y + 44), radius=22, fill=(36, 36, 42))
        d.text((PAD + 18, y + 6), lab, font=f_lab, fill=ACCENT)
        y += 58
        t = re.sub(r"(?<=[.!?…])\s+", "\n", t)
        y = block(d, (PAD, y), t, f_t, (232, 232, 236), W - PAD * 2, lh, max(1, (bottom - y) // int(f_t.size * lh)))
        y += 40

    src = f"출처: {card.get('source', '')} 공식 발표, 원문 링크는 댓글에"
    d.text((PAD, H - PAD - 30), src, font=F("Medium", 26), fill=GRAY)
    if idx < total:
        f_n = F("Bold", 28)
        nx = "다음 AI  →"
        d.text((W - PAD - d.textlength(nx, font=f_n), H - PAD - 32), nx, font=f_n, fill=WHITE)
    return img


def _compose_video(base_png: Path, clip: Path, out: Path) -> bool:
    mw, mh = MEDIA[2] - MEDIA[0], MEDIA[3] - MEDIA[1]
    vf = (f"[1:v]scale={mw}:{mh}:force_original_aspect_ratio=increase,crop={mw}:{mh},setsar=1[v];"
          f"[0:v][v]overlay={MEDIA[0]}:{MEDIA[1]}:shortest=1,format=yuv420p")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(base_png), "-i", str(clip),
           "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
           "-filter_complex", vf + "[out]", "-map", "[out]", "-map", "2:a", "-shortest",
           "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
           "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(out)]
    return subprocess.run(cmd).returncode == 0 and out.exists()


# ---------- 릴스: 대표 소식 하나를 9:16 세로 영상으로 ----------
RW, RH = 1080, 1920
R_VID = (40, 640, RW - 40, 640 + 563)   # 16:9 영상 자리 (1000x563)


def render_reel(post: dict, cfg: dict, card: dict, clip: Path, out: Path) -> bool:
    """릴스용 세로 영상. 인스타 화면의 위쪽 표시줄과 아래쪽 캡션, 오른쪽 버튼에 가리지 않게 글자를 안쪽에 둔다."""
    img = Image.new("RGB", (RW, RH), BLACK)
    d = ImageDraw.Draw(img)
    spaced(d, (PAD, 150), cfg["brand"].upper(), F("Bold", 30), WHITE, 6)
    tag = "오늘의 AI"
    f_tag = F("SemiBold", 30)
    tw = d.textlength(tag, font=f_tag)
    d.rounded_rectangle((RW - PAD - tw - 48, 140, RW - PAD, 192), radius=26, outline=ACCENT, width=2)
    d.text((RW - PAD - tw - 24, 147), tag, font=f_tag, fill=ACCENT)

    hero = card["headline"]
    for size in (92, 84, 76, 68):
        f_hero = F("ExtraBold", size)
        if len(wrap(d, hero, f_hero, RW - PAD * 2)) <= 2:
            break
    y = block(d, (PAD, 260), hero, f_hero, WHITE, RW - PAD * 2, 1.14, 2)
    sub_t = card["product"] + (f"  |  {card['source']}" if card.get("source") else "")
    d.text((PAD, y + 16), sub_t, font=F("Medium", 36), fill=GRAY)

    # 영상 자리 테두리
    d.rounded_rectangle((R_VID[0] - 2, R_VID[1] - 2, R_VID[2] + 2, R_VID[3] + 2), radius=20, outline=(40, 40, 46), width=2)

    body = re.sub(r"(?<=[.!?…])\s+", "\n", str(card.get("what") or card.get("body", "")).strip())
    block(d, (PAD, R_VID[3] + 44), body, F("Medium", 38), (226, 226, 230), RW - PAD * 2 - 120, 1.45, 4)

    n = len(post["cards"])
    cta = f"원리와 나머지 {n - 1}가지는 프로필에서" if n > 1 else "자세한 설명은 프로필에서"
    f_c = F("Bold", 38)
    cw = d.textlength(cta, font=f_c) + 80
    cy = 1478
    d.rounded_rectangle((PAD, cy, PAD + cw, cy + 84), radius=42, fill=ACCENT)
    d.text((PAD + 40, cy + 18), cta, font=f_c, fill=BLACK)
    d.text((PAD, cy + 110), "@" + cfg.get("instagram_handle", ""), font=F("Bold", 34), fill=WHITE)

    base = TMP / f"reel-base-{post['id']}.png"
    img.save(base)
    vw, vh = R_VID[2] - R_VID[0], R_VID[3] - R_VID[1]
    vf = (f"[1:v]scale={vw}:{vh}:force_original_aspect_ratio=increase,crop={vw}:{vh},setsar=1[v];"
          f"[0:v][v]overlay={R_VID[0]}:{R_VID[1]}:shortest=1,format=yuv420p")
    # 7초 데모를 두 번 이어 약 14초로 (릴스는 3초 이상, 끝까지 보는 비율이 중요해 짧게 유지)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(base),
           "-stream_loop", "1", "-i", str(clip), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
           "-filter_complex", vf + "[out]", "-map", "[out]", "-map", "2:a", "-shortest",
           "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
           "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(out)]
    return subprocess.run(cmd).returncode == 0 and out.exists()


def render_post(post: dict, cfg: dict, out_dir: Path, medias: list[dict]) -> list[str]:
    """medias[i]는 cards[i]용 {'kind','path'}. docs 기준 상대 경로 목록을 돌려준다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    paths = []
    cover = out_dir / f"{post['id']}-0.jpg"
    render_cover(post, cfg).save(cover, "JPEG", quality=93)
    paths.append(f"cards/{cover.name}")

    total = len(post["cards"])
    for i, (card, m) in enumerate(zip(post["cards"], medias), 1):
        still = None
        if m["kind"] == "image":
            still = Image.open(m["path"])
        elif m["kind"] == "video":
            png = TMP / f"frame-{i}.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(m["path"]), "-frames:v", "1", str(png)])
            still = Image.open(png) if png.exists() else None
        img = _frame(card, still)
        _text_panel(img, card, i, cfg)

        done = False
        if m["kind"] == "video":
            base = TMP / f"base-{i}.png"
            img.save(base)
            mp4 = out_dir / f"{post['id']}-{i}.mp4"
            if _compose_video(base, m["path"], mp4):
                paths.append(f"cards/{mp4.name}")
                done = True
        if not done:
            jpg = out_dir / f"{post['id']}-{i}.jpg"
            img.save(jpg, "JPEG", quality=93)
            paths.append(f"cards/{jpg.name}")
        # 설명 장: 무엇이 새롭나, 어떻게 동작하나, 눈여겨볼 점 (캐러셀 10장 안에 들어갈 때만)
        if cfg.get("explain_slides", True) and has_explain(card) and len(paths) < 10:
            ex = out_dir / f"{post['id']}-{i}x.jpg"
            render_explain(card, i, total, cfg, still).save(ex, "JPEG", quality=93)
            paths.append(f"cards/{ex.name}")

    # 인스타 캐러셀은 10장까지라 자리가 있을 때만 마지막에 팔로우 안내 장을 붙인다
    if cfg.get("follow_slide", True) and len(paths) < 10:
        end = out_dir / f"{post['id']}-end.jpg"
        render_follow(cfg).save(end, "JPEG", quality=93)
        paths.append(f"cards/{end.name}")
    return paths
