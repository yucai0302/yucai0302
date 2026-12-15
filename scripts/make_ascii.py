#!/usr/bin/env python3
"""把一张图片转成 ASCII 字符画 SVG（终端 / 代码风）。

用法：python scripts/make_ascii.py
输入：assets/hero-src.jpg
输出：assets/hero-ascii.svg
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "hero-src.jpg"
OUT = ROOT / "assets" / "hero-ascii.svg"

WIDTH = 880          # SVG 宽度
COLS = 112           # 字符列数
FS = 12.2            # 字号
ADV = FS * 0.6       # 假设的等宽字符宽度
LINEGAP = 1.0        # 行距系数
PAD = 18
RAMP = " .`',:;~=+*xX#%@"   # 由疏到密
FG = "#c9d1d9"
BG = "#0d1117"
BORDER = "#30363d"
GAMMA = 0.9          # <1 提亮中间调
LEVEL = 130.0        # 归一化亮度分母


def main() -> None:
    im = Image.open(SRC).convert("RGB")
    im = im.convert("L")
    im = ImageOps.invert(im)                      # 白底 -> 近 0
    im = im.point(lambda v: max(0, v - 10))       # 抹掉背景噪点

    rows = max(1, round(COLS * im.height / im.width * (ADV / (FS * LINEGAP))))
    im = im.resize((COLS, rows), Image.LANCZOS)

    px = im.load()
    lines: list[str] = []
    for r in range(rows):
        chars = []
        for c in range(COLS):
            t = min(1.0, (px[c, r] / LEVEL) ** GAMMA)
            chars.append(RAMP[int(t * (len(RAMP) - 1))])
        lines.append("".join(chars).rstrip())

    adv = ADV
    grid_w = COLS * adv
    x = (WIDTH - grid_w) / 2
    height = PAD * 2 + rows * FS * LINEGAP

    parts = []
    for i, line in enumerate(lines):
        if not line:
            continue
        k = len(line)
        y = PAD + FS * 0.82 + i * FS * LINEGAP
        parts.append(
            f'<text x="{x:.1f}" y="{y:.1f}" textLength="{k * adv:.1f}" '
            f'lengthAdjust="spacing" xml:space="preserve">{escape(line)}</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height:.0f}" viewBox="0 0 {WIDTH} {height:.0f}" role="img" aria-label="ascii art">
  <rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{height - 1:.0f}" rx="8" fill="{BG}" stroke="{BORDER}"/>
  <g font-family="ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
     font-size="{FS}" fill="{FG}" xml:space="preserve">
    {"".join(parts)}
  </g>
</svg>
"""
    OUT.write_text(svg, encoding="utf-8")
    print(f"rows={rows} cols={COLS} size={OUT.stat().st_size / 1024:.1f}KB -> {OUT}")


def escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


if __name__ == "__main__":
    main()
