"""Generate crisp multi-size app icons for 听析 (HearParse).

Quiet geometric wordmark (`听 析`) with the signature Apple Action Blue (`#0066cc`)
square dot positioned in the natural top-left negative space above `口`, rendered
with variable-font optical weight across sizes for sharp legibility from 512px
down to 16px system-tray icons.

Outputs under `assets/icons/`:
- `hearparse.ico`:        Multi-frame Windows icon (16, 24, 32, 48, 64, 128, 256px)
                          Uses the single `听` + blue square dot mark at <=32px,
                          and full `听 析` + blue square dot at >=48px.
- `hearparse-512.png`:    512x512 white Apple-style rounded-square app icon
- `hearparse-mark-256.png`: 256x256 single `听` + blue square dot rounded-square mark
- `hearparse-wordmark.png`: Transparent cropped horizontal `听 析` wordmark
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "assets" / "icons"

INK_RGBA = (29, 29, 31, 255)      # #1d1d1f
DOT_RGBA = (0, 102, 204, 255)     # #0066cc (Apple Action Blue)
BORDER_RGBA = (212, 212, 218, 255)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\NotoSansSC-VF.ttf",
    r"C:\Windows\Fonts\Dengl.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
    r"C:\Windows\Fonts\msyhl.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf",
]


def _load_font(size_px: int, weight: int) -> ImageFont.FreeTypeFont:
    for cand in FONT_CANDIDATES:
        p = Path(cand)
        if not p.is_file():
            continue
        # For non-variable DengXian / YaHei, pick bold/regular for small optical weights
        if p.name.lower() in ("dengl.ttf", "msyhl.ttc") and weight >= 420:
            alt_map = {
                "dengl.ttf": "Dengb.ttf" if weight >= 540 else "Deng.ttf",
                "msyhl.ttc": "msyhbd.ttc" if weight >= 540 else "msyh.ttc",
            }
            alt = p.with_name(alt_map[p.name.lower()])
            if alt.is_file():
                p = alt
        font = ImageFont.truetype(str(p), size=size_px)
        try:
            axes = font.get_variation_axes()
            if axes:
                font.set_variation_by_axes([weight])
        except Exception:
            pass
        return font
    raise FileNotFoundError("No suitable CJK sans-serif font found on this machine.")


def _tight_bbox(rgba: Image.Image, thresh: int = 12) -> tuple[int, int, int, int]:
    a = np.asarray(rgba)[..., 3]
    ys, xs = np.where(a > thresh)
    if len(xs) == 0:
        raise ValueError("Rendered glyph contains no visible pixels")
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _render_glyph(ch: str, font: ImageFont.FreeTypeFont) -> Image.Image:
    box = font.size * 2
    canvas = Image.new("RGBA", (box, box), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.text((box // 4, box // 4), ch, font=font, fill=INK_RGBA)
    return canvas.crop(_tight_bbox(canvas))


def _render_ting_with_dot(font_px: int, weight: int, dot_scale: float = 1.0) -> Image.Image:
    """Renders `听` with the quiet blue square dot nestled cleanly above the left `口`."""
    font = _load_font(font_px, weight)
    ting = _render_glyph("听", font)
    tw, th = ting.size

    # Locate the left radical `口` horizontally inside [0, 40%] of `听`
    alpha = np.asarray(ting)[..., 3]
    left_band = alpha[:, : int(tw * 0.40)]
    lys, lxs = np.where(left_band > 40)
    kou_x0 = int(lxs.min()) if len(lxs) else 0
    kou_x1 = int(lxs.max()) if len(lxs) else int(tw * 0.30)
    kou_y0 = int(lys.min()) if len(lys) else int(th * 0.14)
    kou_cx = (kou_x0 + kou_x1) / 2.0

    # Signature crisp square dot proportional to glyph cap height (echoing Logo 01)
    dot_s = max(4, int(round(th * 0.088 * dot_scale)))
    # Place neatly centered above `口` aligned near top of `斤`
    gap_above_kou = max(2, int(round(th * 0.048)))
    dot_y1 = kou_y0 - gap_above_kou
    dot_y0 = dot_y1 - dot_s
    dot_x0 = int(round(kou_cx - dot_s / 2.0))

    # If `口` is tall enough that dot extends slightly above y=0, pad top cleanly
    top_pad = max(0, -dot_y0)
    out = Image.new("RGBA", (tw, th + top_pad), (0, 0, 0, 0))
    out.alpha_composite(ting, (0, top_pad))
    draw = ImageDraw.Draw(out)
    r = max(0, int(round(dot_s * 0.10)))
    draw.rounded_rectangle(
        [dot_x0, dot_y0 + top_pad, dot_x0 + dot_s - 1, dot_y0 + top_pad + dot_s - 1],
        radius=r,
        fill=DOT_RGBA,
    )
    return out.crop(_tight_bbox(out))


def _render_wordmark(font_px: int = 420, weight: int = 290, dot_scale: float = 1.0) -> Image.Image:
    """Renders balanced horizontal `听 析` wordmark with quiet blue square dot."""
    font = _load_font(font_px, weight)
    ting_dot = _render_ting_with_dot(font_px, weight, dot_scale=dot_scale)
    xi = _render_glyph("析", font)

    # Align visual bottoms of `听` and `析`
    ting_plain_h = _render_glyph("听", font).height
    top_extra = max(0, ting_dot.height - ting_plain_h)
    base_h = max(ting_plain_h, xi.height)
    total_h = max(ting_dot.height, base_h)

    gap = int(round(font_px * 0.22))
    canvas = Image.new("RGBA", (ting_dot.width + gap + xi.width, total_h), (0, 0, 0, 0))
    canvas.alpha_composite(ting_dot, (0, total_h - ting_dot.height))
    xi_y = total_h - xi.height - max(0, (ting_plain_h - xi.height) // 2)
    canvas.alpha_composite(xi, (ting_dot.width + gap, max(0, xi_y)))
    _ = top_extra
    return canvas.crop(_tight_bbox(canvas))


def _render_squircle(fg_rgba: Image.Image, size: int, fill_ratio: float) -> Image.Image:
    """Centers fg inside a pure-white Apple-style rounded-square tile with crisp border."""
    ss = 4 if size <= 64 else 2
    S = size * ss
    tile = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    margin = max(1, int(round(S * 0.03)))
    rad = int(round((S - margin * 2) * 0.225))
    border_w = max(1, int(round(ss * (1.2 if size >= 48 else 0.9))))
    draw.rounded_rectangle(
        [margin, margin, S - margin - 1, S - margin - 1],
        radius=rad,
        fill=(255, 255, 255, 255),
        outline=BORDER_RGBA,
        width=border_w,
    )

    inner = int(round((S - margin * 2) * fill_ratio))
    scale = min(inner / fg_rgba.width, inner / fg_rgba.height)
    nw = max(1, int(round(fg_rgba.width * scale)))
    nh = max(1, int(round(fg_rgba.height * scale)))
    resized = fg_rgba.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = (S - nw) // 2
    oy = (S - nh) // 2
    tile.alpha_composite(resized, (ox, oy))
    return tile.resize((size, size), Image.Resampling.LANCZOS)


def _build_contact_sheet(
    ico_frames: dict[int, Image.Image],
    wordmark: Image.Image,
    out_path: Path,
) -> None:
    sizes = [256, 128, 64, 48, 32, 24, 16]
    gap = 20
    pad = 24
    w = pad * 2 + sum(max(s, 36) for s in sizes) + gap * (len(sizes) - 1)
    row_h = 256 + 44
    wm_h = 180
    sheet = Image.new("RGBA", (w, row_h * 2 + wm_h), (245, 245, 247, 255))
    draw = ImageDraw.Draw(sheet)
    draw.rectangle([0, row_h, w, row_h * 2], fill=(24, 24, 27, 255))
    draw.rectangle([0, row_h * 2, w, row_h * 2 + wm_h], fill=(255, 255, 255, 255))

    for row_idx, txt_color in ((0, (29, 29, 31, 255)), (1, (245, 245, 247, 255))):
        x = pad
        base_y = row_idx * row_h + 18
        for s in sizes:
            slot = max(s, 36)
            im = ico_frames[s]
            ix = x + (slot - s) // 2
            iy = base_y + (256 - s) // 2
            sheet.alpha_composite(im, (ix, iy))
            draw.text((x + slot // 2 - 10, base_y + 260), f"{s}px", fill=txt_color)
            x += slot + gap

    # Wordmark strip at bottom
    scale = min((w - 120) / wordmark.width, (wm_h - 60) / wordmark.height)
    wm_r = wordmark.resize(
        (max(1, int(wordmark.width * scale)), max(1, int(wordmark.height * scale))),
        Image.Resampling.LANCZOS,
    )
    sheet.alpha_composite(wm_r, ((w - wm_r.width) // 2, row_h * 2 + (wm_h - wm_r.height) // 2))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate HearParse (听析) desktop & web icons")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--preview", default="", help="Optional path for light/dark preview sheet PNG")
    args = parser.parse_args(argv)

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    # 1. Transparent horizontal wordmark (quiet light weight, matching Logo 01)
    wm_display = _render_wordmark(font_px=420, weight=280, dot_scale=1.08)
    wm_pad = 28
    wm_out = Image.new("RGBA", (wm_display.width + wm_pad * 2, wm_display.height + wm_pad * 2), (0, 0, 0, 0))
    wm_out.alpha_composite(wm_display, (wm_pad, wm_pad))
    wm_path = out / "hearparse-wordmark.png"
    wm_out.save(wm_path)

    # 2. 512x512 full wordmark rounded-square app icon
    wm_512 = _render_wordmark(font_px=420, weight=340, dot_scale=1.18)
    app_512 = _render_squircle(wm_512, 512, fill_ratio=0.78)
    app_512_path = out / "hearparse-512.png"
    app_512.save(app_512_path)

    # 3. 256x256 single `听` + blue square dot mark (tray, nav, favicon)
    mark_256_art = _render_ting_with_dot(font_px=380, weight=460, dot_scale=1.35)
    mark_256 = _render_squircle(mark_256_art, 256, fill_ratio=0.68)
    mark_256_path = out / "hearparse-mark-256.png"
    mark_256.save(mark_256_path)

    # 4. Multi-resolution Windows .ico with true optical weight scaling
    frames: dict[int, Image.Image] = {
        256: _render_squircle(_render_wordmark(380, 350, 1.20), 256, fill_ratio=0.78),
        128: _render_squircle(_render_wordmark(320, 390, 1.28), 128, fill_ratio=0.80),
        64: _render_squircle(_render_wordmark(280, 440, 1.38), 64, fill_ratio=0.82),
        48: _render_squircle(_render_wordmark(260, 480, 1.45), 48, fill_ratio=0.82),
        32: _render_squircle(_render_ting_with_dot(260, 500, 1.48), 32, fill_ratio=0.70),
        24: _render_squircle(_render_ting_with_dot(260, 540, 1.56), 24, fill_ratio=0.72),
        16: _render_squircle(_render_ting_with_dot(260, 580, 1.68), 16, fill_ratio=0.74),
    }
    ico_path = out / "hearparse.ico"
    ordered = [frames[s] for s in (256, 128, 64, 48, 32, 24, 16)]
    ordered[0].save(ico_path, format="ICO", append_images=ordered[1:])

    if args.preview:
        _build_contact_sheet(frames, wm_display, Path(args.preview).resolve())

    for p in (ico_path, app_512_path, mark_256_path, wm_path):
        print(f"OK: {p} ({p.stat().st_size:,} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
