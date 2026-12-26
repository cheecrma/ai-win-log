"""데모 영상 다듬기: 볼 만한 구간 찾기, 화면을 채워 잘라도 되는지 판단하기.
영상을 작은 흑백 화면으로 줄여 움직임과 윤곽이 어디에 몰려 있는지 잰다."""
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

GW, GH, FPS = 96, 54, 2          # 분석용 화면 크기, 초당 장수


@dataclass
class Frame:
    detail: float                # 화면이 얼마나 차 있나 (빈 화면, 단색이면 0에 가깝다)
    motion: float                # 앞 장면과 얼마나 다른가
    cols: list                   # 가로 위치별 볼거리의 양
    flat: float = 0.0            # 단색 면적 비율 (글자 화면, 앱 화면은 높고 촬영 장면은 낮다)
    raw: bytes = b""


def probe(path: Path) -> tuple[int, int, float]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, timeout=30).stdout
    d = json.loads(out or "{}")
    s = (d.get("streams") or [{}])[0]
    return int(s.get("width", 0)), int(s.get("height", 0)), float(d.get("format", {}).get("duration", 0) or 0)


def scan(path: Path) -> list[Frame]:
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf",
                          f"fps={FPS},scale={GW}:{GH},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, timeout=180).stdout
    size, frames, prev = GW * GH, [], None
    for k in range(len(raw) // size):
        f = raw[k * size:(k + 1) * size]
        flat = 0
        edge = [0] * GW
        move = [0] * GW
        for y in range(GH):
            row = f[y * GW:(y + 1) * GW]
            for x in range(GW - 1):
                df = abs(row[x + 1] - row[x])
                edge[x] += df
                flat += df <= 1
            if prev is not None:
                old = prev[y * GW:(y + 1) * GW]
                for x in range(GW):
                    move[x] += abs(row[x] - old[x])
        detail, motion = sum(edge) / size, sum(move) / size
        frames.append(Frame(detail, motion, [e + 2 * m for e, m in zip(edge, move)], flat / size, f))
        prev = f
    if len(frames) > 1:
        frames[0].motion = frames[1].motion
    return frames


def best_window(frames: list[Frame], seconds: float, avoid: tuple[float, float] | None = None) -> tuple[float, float]:
    """움직임이 많고 빈 화면이 없는 구간의 (시작, 길이). avoid 구간과는 최대한 겹치지 않게 고른다."""
    total = len(frames) / FPS
    n = max(1, int(min(seconds, total) * FPS))
    best, best_score = 0, -1e9
    for i in range(len(frames) - n + 1):
        win = frames[i:i + n]
        blank = sum(1 for f in win if f.detail < 1.0) / n
        # 장면 전환은 차이가 매우 크게 나오므로 상한을 둔다
        score = sum(min(f.motion, 14) for f in win) / n + 0.4 * sum(min(f.detail, 12) for f in win) / n
        score -= 12 * max(0.0, sum(f.flat for f in win) / n - 0.4)  # 글자만 있는 인트로보다 실제 장면
        score -= 25 * blank + (12 if win[0].detail < 1.0 else 0)
        if avoid:
            over = max(0.0, min(i / FPS + n / FPS, sum(avoid)) - max(i / FPS, avoid[0]))
            score -= 20 * over / (n / FPS)
        if score > best_score:
            best, best_score = i, score
    return best / FPS, n / FPS


def overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(sum(a), sum(b)) - max(a[0], b[0])) / max(0.1, min(a[1], b[1]))


def seam(part: list[Frame]) -> float:
    """늘 같은 자리에 있는 세로 경계의 세기(0~1). 화면 분할 비교나 앱 화면은 높고, 카메라로 찍은 장면은 낮다."""
    pick = part[:: max(1, len(part) // 8)][:8]
    best = 0.0
    for x in range(6, GW - 7):
        rows = 0
        for y in range(GH):
            i = y * GW + x
            hits = sum(1 for f in pick if max(abs(f.raw[i + 1] - f.raw[i]), abs(f.raw[i + 1] - f.raw[i - 1])) > 14)
            rows += hits >= 0.8 * len(pick)
        best = max(best, rows / GH)
    return best


def twin(part: list[Frame]) -> float:
    """왼쪽 절반과 오른쪽 절반이 얼마나 닮았나(-1~1). 좌우 비교 영상을 찾는다."""
    vals = []
    half = GW // 2
    for f in part[:: max(1, len(part) // 5)][:5]:
        a = [f.raw[y * GW + x] for y in range(8, GH - 4) for x in range(2, half - 2)]
        b = [f.raw[y * GW + x + half] for y in range(8, GH - 4) for x in range(2, half - 2)]
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        va, vb = sum((x - ma) ** 2 for x in a), sum((x - mb) ** 2 for x in b)
        cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
        vals.append(cov / (va * vb) ** 0.5 if va and vb else 0)
    return sorted(vals)[len(vals) // 2] if vals else 0.0


def framing(frames: list[Frame], window: tuple[float, float], w: int, h: int) -> dict:
    """세로 화면에 얼마나 크게 넣을 수 있나. 잘라도 볼거리가 남으면 크게, 아니면(앱 화면, 비교 영상) 전체를 보여준다.
    tall=4:5로 채움, square=1:1, wide=자르지 않음. cx는 잘라낼 가운데 위치(0~1)."""
    if w <= h:
        return {"mode": "tall", "cx": 0.5}
    part = frames[int(window[0] * FPS): int(sum(window) * FPS)] or frames
    # 글자, 앱 화면(단색이 많다), 화면 분할, 좌우 비교는 잘리면 뜻을 알 수 없으니 전체를 보여준다
    if sum(f.flat for f in part) / len(part) > 0.48 or seam(part) >= 0.45 or twin(part) > 0.6:
        return {"mode": "wide", "cx": 0.5}
    cols = [sum(f.cols[x] for f in part) for x in range(GW)]
    whole = sum(cols) or 1
    for mode, ar, keep in (("tall", 4 / 5, 0.5), ("square", 1.0, 0.6)):
        n = min(GW, max(1, round(GW * ar * h / w)))
        sums = [sum(cols[i:i + n]) for i in range(GW - n + 1)]
        i = max(range(len(sums)), key=lambda k: (sums[k], -abs(k + n / 2 - GW / 2)))
        if sums[i] / whole >= keep:
            return {"mode": mode, "cx": (i + n / 2) / GW}
    return {"mode": "wide", "cx": 0.5}
