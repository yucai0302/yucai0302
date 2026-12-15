#!/usr/bin/env python3
"""生成 GitHub 个人主页 README 所需的 SVG 资源。

产出：
  assets/terminal.svg      终端风 neofetch 卡片（点阵头像 + 系统信息）
  assets/contrib.svg       近一年贡献热力图
  assets/btn-*.svg         三个链接按钮

用法：python scripts/generate.py
环境变量：GH_TOKEN（可选，GitHub Action 里用 secrets.GITHUB_TOKEN）
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
CACHE = ROOT / ".cache"
CFG = json.loads((ROOT / "profile.config.json").read_text(encoding="utf-8"))
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
LOGIN = CFG["login"]
UA = "Mozilla/5.0 (compatible; profile-readme-generator)"

# GitHub 暗色主题配色
BG = "#0d1117"
CARD = "#161b22"
BORDER = "#30363d"
TEXT = "#e6edf3"
MUTED = "#8b949e"
DIM = "#5c6570"
ACCENT = "#f0883e"
GREEN = "#3fb950"
MONO = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
LEVELS = ["#21262d", "#0e4429", "#006d32", "#26a641", "#39d353"]


# ---------------------------------------------------------------- 网络
def _headers(api: bool) -> dict:
    h = {"User-Agent": UA}
    if api:
        h["Accept"] = "application/vnd.github+json"
        h["X-GitHub-Api-Version"] = "2022-11-28"
        if TOKEN:
            h["Authorization"] = f"Bearer {TOKEN}"
    return h


def get(url: str, api: bool = True) -> bytes:
    last: Exception | None = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=_headers(api))
            with urllib.request.urlopen(req, timeout=40) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


def get_json(url: str):
    return json.loads(get(url).decode("utf-8"))


def esc(s: object) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def num(n: int) -> str:
    return f"{n:,}"


# ---------------------------------------------------------------- 数据
def fetch_user() -> dict:
    return get_json(f"https://api.github.com/users/{LOGIN}")


def fetch_repos() -> list:
    repos = []
    page = 1
    while True:
        chunk = get_json(
            f"https://api.github.com/users/{LOGIN}/repos"
            f"?per_page=100&page={page}&sort=pushed&type=owner"
        )
        repos.extend(chunk)
        if len(chunk) < 100 or page >= 3:
            break
        page += 1
    return repos


PROG_LANGS = {
    "Python", "TypeScript", "JavaScript", "Go", "Dart", "Java", "Kotlin", "Swift",
    "Rust", "C", "C++", "C#", "Ruby", "PHP", "Lua", "Shell", "Objective-C",
}
MARKUP_LANGS = {
    "HTML", "CSS", "SCSS", "Vue", "Svelte", "Jupyter Notebook", "Markdown",
    "Dockerfile", "Makefile", "Batchfile", "PowerShell", "Astro", "MDX",
}


def language_stats(repos: list) -> tuple[str, str]:
    prog: dict[str, int] = {}
    other: dict[str, int] = {}
    for r in repos:
        lang = r.get("language")
        if not lang:
            continue
        bucket = prog if lang in PROG_LANGS else other
        bucket[lang] = bucket.get(lang, 0) + 1
    top_prog = sorted(prog.items(), key=lambda kv: -kv[1])[:3]
    top_other = sorted(other.items(), key=lambda kv: -kv[1])[:4]
    return (
        ", ".join(k for k, _ in top_prog) or "Python, TypeScript, Go",
        ", ".join(k for k, _ in top_other) or "HTML, CSS, SQL, YAML, Markdown",
    )


def loc_and_top_language(repos: list) -> tuple[int, str, int]:
    """返回 (代码行数估计, 占比最高的语言, 占比百分比)。"""
    ranked = sorted(repos, key=lambda r: -r.get("size", 0))[:12]
    bytes_by_lang: dict[str, int] = {}
    ok = False
    for r in ranked:
        try:
            data = get_json(
                f"https://api.github.com/repos/{LOGIN}/{r['name']}/languages"
            )
            for k, v in data.items():
                bytes_by_lang[k] = bytes_by_lang.get(k, 0) + v
            ok = True
        except Exception:
            continue
    if not ok:
        for r in ranked:
            key = r.get("language") or "Other"
            bytes_by_lang[key] = bytes_by_lang.get(key, 0) + r.get("size", 0) * 1024
    total_bytes = sum(bytes_by_lang.values())
    lines = int(total_bytes / 38)
    if bytes_by_lang and total_bytes:
        top, top_bytes = max(bytes_by_lang.items(), key=lambda kv: kv[1])
        pct = round(top_bytes * 100 / total_bytes)
    else:
        top, pct = "Python", 0
    return lines, top, pct


def fetch_commit_total() -> int:
    try:
        data = get_json(
            f"https://api.github.com/search/commits?q=author:{LOGIN}&per_page=1"
        )
        return int(data.get("total_count", 0))
    except Exception:
        return 0


def fetch_pr_total() -> int:
    try:
        data = get_json(
            f"https://api.github.com/search/issues?q=author:{LOGIN}+type:pr&per_page=1"
        )
        return int(data.get("total_count", 0))
    except Exception:
        return 0


def fetch_contributions() -> dict:
    html = get(f"https://github.com/users/{LOGIN}/contributions", api=False).decode(
        "utf-8", "ignore"
    )
    cells: dict[str, int] = {}
    for tag in re.findall(r"<td[^>]*>", html):
        d = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
        lv = re.search(r'data-level="(\d)"', tag)
        if d and lv:
            cells[d.group(1)] = min(int(lv.group(1)), 4)
    total = 0
    m = re.search(r"([\d,]+)\s*\n?\s*contributions?\s*\n?\s*in the last year", html)
    if m:
        total = int(m.group(1).replace(",", ""))
    else:
        total = sum(1 for v in cells.values() if v > 0)
    return {"cells": cells, "total": total}


def fetch_avatar(url: str) -> Path | None:
    target = CACHE / "avatar.png"
    try:
        raw = get(url, api=False)
        target.write_bytes(raw)
        return target
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 头像下载失败: {exc}", file=sys.stderr)
        return target if target.exists() else None


def uptime(created_at: str) -> str:
    created = dt.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    now = dt.datetime.now(dt.timezone.utc)
    days = max((now - created).days, 0)
    years, rest = divmod(days, 365)
    months, dd = divmod(rest, 30)
    parts = []
    if years:
        parts.append(f"{years} year{'s' if years > 1 else ''}")
    if months:
        parts.append(f"{months} month{'s' if months > 1 else ''}")
    parts.append(f"{dd} day{'s' if dd != 1 else ''}")
    return ", ".join(parts)


# ---------------------------------------------------------------- 点阵头像
def halftone(avatar: Path | None, x: float, y: float, w: float, h: float, cols: int = 68) -> str:
    """把图片转成点阵：白底自动抠掉，点大小跟着明暗走。"""
    if not avatar or not avatar.exists():
        return ""
    rows = max(1, round(cols * h / w))
    im = Image.open(avatar).convert("RGB")
    target = w / h
    iw, ih = im.size
    if iw / ih > target:                      # 过宽 → 左右裁切
        nw = int(ih * target)
        left = (iw - nw) // 2
        im = im.crop((left, 0, left + nw, ih))
    else:                                     # 过高 → 上下裁切（略偏上，保住主体）
        nh = int(iw / target)
        top = int((ih - nh) * 0.25)
        im = im.crop((0, top, iw, top + nh))

    gray = im.convert("L")
    # 掩膜：饱和度高的（主体）或明显偏暗的（眼睛、手脚阴影）保留；
    # 白底和脚下浅灰投影饱和度低、亮度高，会被排除
    sat = im.convert("HSV").split()[1]
    mask = Image.eval(sat, lambda v: 255 if v > 55 else 0)
    dark = gray.point(lambda v: 255 if v < 205 else 0)
    mask = ImageChops.lighter(mask, dark)

    gray = gray.resize((cols, rows), Image.LANCZOS)
    mask = mask.resize((cols, rows), Image.LANCZOS)
    rgb = im.resize((cols, rows), Image.LANCZOS)
    gp, mp, px = gray.load(), mask.load(), rgb.load()

    cw, ch = w / cols, h / rows
    rmax = min(cw, ch) * 0.46
    parts = []
    for r in range(rows):
        for c in range(cols):
            if mp[c, r] < 110:                # 背景
                continue
            t = max((gp[c, r] / 255), 0.15) ** 0.95
            radius = rmax * (0.74 + 0.26 * t)
            base = px[c, r]
            # 略微提亮，避免深色的手脚糊在暗背景里
            col = "#%02x%02x%02x" % tuple(
                min(255, int(base[i] * 1.12 + 10)) for i in range(3)
            )
            parts.append(
                f'<circle cx="{x + cw * (c + 0.5):.1f}" cy="{y + ch * (r + 0.5):.1f}" '
                f'r="{radius:.1f}" fill="{col}"/>'
            )
    return "".join(parts)


# ---------------------------------------------------------------- 终端卡片
FS = 11.0          # 字号
CW = 6.6           # 等宽字符宽度估算
LH = 16.5          # 行高
LX = 316.0         # 标签列
VX = 520.0         # 数值列
K2 = 712.0         # 右列标签右边界
RX = 850.0         # 右边界


def kv(k: str, v: str, y: float, accent: bool = False) -> str:
    x0 = LX + len(k) * CW + 6
    x1 = VX - 8
    dots = ""
    if v and x1 > x0:
        dots = dots_line(x0, x1, y)
    return (
        f'<text x="{LX}" y="{y:.1f}" fill="{ACCENT if accent else MUTED}">{esc(k)}</text>'
        f"{dots}"
        f'<text x="{VX}" y="{y:.1f}" fill="{TEXT}">{esc(v)}</text>'
    )


def dots_line(x0: float, x1: float, y: float) -> str:
    if x1 <= x0:
        return ""
    return (
        f'<line x1="{x0:.1f}" y1="{y - 3.6:.1f}" x2="{x1:.1f}" y2="{y - 3.6:.1f}" '
        f'stroke="{DIM}" stroke-width="1.5" stroke-linecap="round" '
        f'stroke-dasharray="0.1 5.2"/>'
    )


def stat(k: str, v: str, k2: str, v2: str, y: float) -> str:
    x0 = LX + len(k) * CW + 6
    x2 = K2 + 6
    return (
        f'<text x="{LX}" y="{y:.1f}" fill="{MUTED}">{esc(k)}</text>'
        f"{dots_line(x0, VX - 8, y)}"
        f'<text x="{VX}" y="{y:.1f}" fill="{TEXT}">{esc(v)}</text>'
        f'<text x="{K2}" y="{y:.1f}" fill="{MUTED}" text-anchor="end">{esc(k2)}</text>'
        f"{dots_line(x2, RX - len(v2) * CW - 8, y)}"
        f'<text x="{RX}" y="{y:.1f}" fill="{TEXT}" text-anchor="end">{esc(v2)}</text>'
    )


def build_terminal(
    user: dict, repos: list, commits: int, prs: int, contributions: int, avatar: Path | None
) -> str:
    prog, other = language_stats(repos)
    rows: list[str] = []
    y = 88.0

    def add(s: str) -> None:
        nonlocal y
        rows.append(s)
        y += LH

    add(
        f'<text x="{LX}" y="{y:.1f}" fill="{ACCENT}" font-weight="700">'
        f'{esc(CFG["prompt_user"])}@{esc(LOGIN)}</text>'
    )
    add(f'<text x="{LX}" y="{y:.1f}" fill="{DIM}">{"-" * 24}</text>')
    add(kv("OS:", CFG["os"], y))
    add(kv("Uptime:", uptime(user["created_at"]), y))
    add(kv("Kernel:", CFG["kernel"], y))
    add(kv("Shell:", CFG["shell"], y))
    add(kv("IDE:", CFG["ide"], y))
    add("")
    add(kv("Languages.Programming:", prog, y, True))
    add(kv("Languages.Computer:", other, y, True))
    add(kv("Languages.Real:", CFG["languages_real"], y, True))
    add("")
    for k, v in CFG["focus"]:
        add(kv(k, v, y, True))
    add(kv("Hobbies:", CFG["hobbies"], y, True))
    add("")
    add(kv("Contact:", "", y, True))
    add(kv("Email:", CFG["email"], y))
    add(kv("Portfolio:", CFG["portfolio"]["label"], y))
    add(kv("GitHub:", f"github.com/{LOGIN}", y))
    add("")
    add(kv("GitHub Stats:", "", y, True))

    stars = sum(r.get("stargazers_count", 0) for r in repos)
    loc, top_lang, pct = loc_and_top_language(repos)
    add(stat("Repos:", num(user["public_repos"]), "Stars:", num(stars), y))
    add(stat("Commits:", num(commits), "Followers:", num(user["followers"]), y))
    add(stat("Contributions:", num(contributions), "Following:", num(user["following"]), y))
    add(stat("Pull Requests:", num(prs), "Gists:", num(user.get("public_gists", 0)), y))
    add(stat("Lines of Code:", f"~ {num(loc)}", f"{top_lang}:", f"{pct}%", y))

    height = y + 20
    portrait = halftone(avatar, 34, (height - 392) / 2, 250, 392)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="{height:.0f}" viewBox="0 0 880 {height:.0f}" fill="none" role="img" aria-label="{esc(LOGIN)} terminal card">
  <rect x="0.5" y="0.5" width="879" height="{height - 1:.0f}" rx="8" fill="{CARD}" stroke="{BORDER}"/>
  <text x="20" y="24" fill="{MUTED}" font-size="11.5" font-family="{MONO}">{esc(LOGIN)} / README.md</text>
  <g opacity=".75" stroke="{MUTED}" stroke-width="1.3" fill="none" transform="translate(842 12)">
    <path d="M11.5 1.5l3 3L5 14H2v-3z"/><path d="M9.5 3.5l3 3"/>
  </g>
  <rect x="16.5" y="40.5" width="847" height="{height - 56:.0f}" rx="6" fill="{BG}" stroke="{BORDER}"/>
  <clipPath id="shot"><rect x="18" y="42" width="844" height="{height - 59:.0f}" rx="5"/></clipPath>
  <g clip-path="url(#shot)" font-family="{MONO}" font-size="{FS}">
    {portrait}
    <g>{"".join(rows)}</g>
    <text x="36" y="{height - 30:.1f}" fill="{ACCENT}">&gt;</text>
    <rect x="52" y="{height - 39:.1f}" width="7" height="12" fill="{ACCENT}" opacity=".85"/>
  </g>
</svg>
"""


# ---------------------------------------------------------------- 按钮
ICONS = {
    "window": (
        '<rect x="0.7" y="1.7" width="16.6" height="13.6" rx="2.2" stroke="currentColor" '
        'stroke-width="1.4"/><line x1="0.7" y1="6.2" x2="17.3" y2="6.2" stroke="currentColor" '
        'stroke-width="1.2"/><circle cx="3.6" cy="4" r="0.85" fill="currentColor"/>'
        '<circle cx="6.3" cy="4" r="0.85" fill="currentColor"/>'
    ),
    "mail": (
        '<rect x="0.7" y="2.9" width="16.6" height="12.2" rx="2.2" stroke="currentColor" '
        'stroke-width="1.4"/><path d="M1.6 4.4 9 10l7.4-5.6" stroke="currentColor" '
        'stroke-width="1.3" fill="none" stroke-linecap="round"/>'
    ),
    "github": (
        '<g transform="scale(0.75)"><path fill="currentColor" d="M12 .297c-6.63 0-12 5.373-12 '
        '12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04'
        '-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729'
        '.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776'
        '.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135'
        '-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 '
        '2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 '
        '1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 '
        '2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/>'
        "</g>"
    ),
}


def build_button(label: str, icon: str) -> str:
    w, h = 320, 56
    fs = 12.0
    track = fs * 0.62 + 1.1
    text_w = len(label) * track
    group = 18 + 10 + text_w
    sx = (w - group) / 2
    icon_x = sx
    text_x = sx + 28
    idiom = {"window": 18, "mail": 18, "github": 18}[icon]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none" role="img" aria-label="{esc(label)}">
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="6" fill="{BG}" stroke="{BORDER}"/>
  <g transform="translate({icon_x:.1f} 20)" style="color:{ACCENT}">{ICONS[icon]}</g>
  <text x="{text_x:.1f}" y="33" fill="{TEXT}" letter-spacing="1.1" font-size="{fs}"
        font-family="{MONO}">{esc(label)}</text>
</svg>
"""


# ---------------------------------------------------------------- 热力图
def build_contrib(data: dict) -> str:
    cells = data["cells"]
    if not cells:
        dates = []
    else:
        dates = sorted(cells)
    start = dt.date.fromisoformat(dates[0]) if dates else dt.date.today()
    start -= dt.timedelta(days=(start.weekday() + 1) % 7)  # 回退到周日
    end = dt.date.fromisoformat(dates[-1]) if dates else dt.date.today()
    end += dt.timedelta(days=(6 - ((end.weekday() + 1) % 7)))
    cols = ((end - start).days // 7) + 1
    cols = max(cols, 1)

    cell, gap = 12, 3
    step = cell + gap
    pad = 20
    label_w = 34
    width = 880                                  # 与终端卡片同宽，README 里对齐
    grid_w = cols * step - gap
    offset = max((width - pad * 2 - label_w - grid_w) / 2, 0)
    top = 62
    grid_h = 7 * step - gap
    height = top + grid_h + 34

    def cx(c: int) -> float:
        return pad + label_w + offset + c * step

    def cy(r: int) -> int:
        return top + r * step

    parts = []
    for c in range(cols):
        for r in range(7):
            day = start + dt.timedelta(days=c * 7 + r)
            lv = cells.get(day.isoformat(), 0)
            parts.append(
                f'<rect x="{cx(c)}" y="{cy(r)}" width="{cell}" height="{cell}" rx="2.5" '
                f'fill="{LEVELS[lv]}"/>'
            )

    # 月份标签
    months = []
    last_month = None
    last_col = -9
    for c in range(cols):
        d = start + dt.timedelta(days=c * 7)
        if d.month != last_month and c - last_col >= 3 and (d.day <= 7):
            months.append(
                f'<text x="{cx(c)}" y="{top - 10}" fill="{MUTED}" font-size="10.5" '
                f'font-family="{MONO}">{d.strftime("%b")}</text>'
            )
            last_month = d.month
            last_col = c
        elif d.month != last_month and c - last_col >= 3:
            last_month = d.month

    weekdays = "".join(
        f'<text x="{pad + label_w + offset - 8}" y="{cy(r) + 9}" fill="{MUTED}" font-size="10.5" '
        f'text-anchor="end" font-family="{MONO}">{name}</text>'
        for r, name in ((1, "Mon"), (3, "Wed"), (5, "Fri"))
    )

    legend_y = top + grid_h + 16
    legend_x = width - pad - 5 * (11 + 4) - 34
    legend = "".join(
        f'<rect x="{legend_x + i * 15}" y="{legend_y - 10}" width="11" height="11" rx="2" '
        f'fill="{LEVELS[i]}"/>'
        for i in range(5)
    )
    legend += (
        f'<text x="{legend_x - 8}" y="{legend_y}" fill="{MUTED}" font-size="10.5" '
        f'text-anchor="end" font-family="{MONO}">Less</text>'
        f'<text x="{legend_x + 5 * 15 + 4}" y="{legend_y}" fill="{MUTED}" font-size="10.5" '
        f'font-family="{MONO}">More</text>'
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-label="contributions in the last year">
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="6" fill="{CARD}" stroke="{BORDER}"/>
  <text x="{pad}" y="30" fill="{TEXT}" font-size="13" font-weight="600"
        font-family="-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif">{num(data["total"])} contributions in the last year</text>
  {"".join(months)}
  {weekdays}
  {"".join(parts)}
  {legend}
</svg>
"""


# ---------------------------------------------------------------- 主流程
def collect() -> tuple[dict, list, int, int, dict]:
    """抓数据；失败时回退到上次缓存（API 限流时也能出图）。"""
    cache_file = CACHE / "data.json"
    try:
        print(f"[1/5] 拉取 {LOGIN} 的资料…")
        user = fetch_user()
        repos = fetch_repos()
        print(f"      仓库 {len(repos)} 个")

        print("[2/5] 拉取提交 / PR 数…")
        commits = fetch_commit_total()
        prs = fetch_pr_total()
        print(f"      commits={commits} prs={prs}")

        print("[3/5] 拉取贡献热力图…")
        contrib = fetch_contributions()
        print(f"      一年内贡献 {contrib['total']}")

        cache_file.write_text(
            json.dumps(
                {"user": user, "repos": repos, "commits": commits, "prs": prs, "contrib": contrib},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return user, repos, commits, prs, contrib
    except Exception as exc:  # noqa: BLE001
        if not cache_file.exists():
            raise
        print(f"[warn] 拉取失败（{exc}），改用 .cache/data.json")
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        return data["user"], data["repos"], data["commits"], data["prs"], data["contrib"]


def bump_readme_version() -> str:
    """给 README 里的 SVG 地址加内容版本号，绕开 GitHub camo 的 URL 级缓存。"""
    hasher = hashlib.sha1()
    for f in sorted(ASSETS.glob("*.svg")):
        hasher.update(f.read_bytes())
    ver = hasher.hexdigest()[:8]

    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    new_text = re.sub(r"(assets/[\w.-]+\.svg)(\?v=[0-9a-f]+)?", rf"\1?v={ver}", text)
    if new_text != text:
        readme.write_text(new_text, encoding="utf-8")
    return ver


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)

    user, repos, commits, prs, contrib = collect()

    print("[4/5] 渲染图形…")
    local_portrait = ASSETS / "portrait-src.png"
    avatar = local_portrait if local_portrait.exists() else fetch_avatar(user["avatar_url"])
    (ASSETS / "terminal.svg").write_text(
        build_terminal(user, repos, commits, prs, contrib["total"], avatar), encoding="utf-8"
    )
    (ASSETS / "contrib.svg").write_text(build_contrib(contrib), encoding="utf-8")
    for btn in CFG["buttons"]:
        (ASSETS / btn["file"]).write_text(
            build_button(btn["label"], btn["icon"]), encoding="utf-8"
        )
    ver = bump_readme_version()
    print(f"[5/5] 完成 → assets/（版本号 {ver}）")


if __name__ == "__main__":
    main()
