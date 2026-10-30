"""Render blank and filled practice forms and simulate scan artifacts."""

import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:
    from .templates import FormTemplate
except ImportError:
    from templates import FormTemplate



FONT_DIR = Path(__file__).resolve().parent / "fonts"
PRINTED_FONT = FONT_DIR / "DejaVuSansMono.ttf"
HANDWRITING_FONTS = [
    FONT_DIR / "PatrickHand-Regular.ttf",
    FONT_DIR / "Kalam-Regular.ttf",
    FONT_DIR / "Caveat-wght.ttf",
]


def _get_font(size: int, r: random.Random | None = None, handwriting: bool = False) -> ImageFont.ImageFont:
    """Load a bundled handwriting font or a stable system fallback."""
    if handwriting:
        candidates = [path for path in HANDWRITING_FONTS if path.exists()]
        if candidates:
            path = r.choice(candidates) if r else candidates[0]
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                pass
    else:
        return ImageFont.truetype(str(PRINTED_FONT), size)
    candidates = [
        "/System/Library/Fonts/Supplemental/Courier New.ttf",
        "/System/Library/Fonts/Supplemental/Georgia.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _jittered_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    x: int,
    y: int,
    font: ImageFont.ImageFont,
    r: random.Random,
    ink_color: tuple,
    char_jitter: int = 3,
) -> None:
    """Draw text character-by-character with jitter, a small slant, and ink variation."""
    cx = x
    slant = r.uniform(-0.12, 0.12)
    for index, ch in enumerate(text):
        jx = r.randint(-char_jitter, char_jitter)
        jy = r.randint(-char_jitter, char_jitter)
        pressure = r.randint(-18, 12)
        color = tuple(max(0, min(255, channel + pressure)) for channel in ink_color)
        draw.text((cx + jx + int(index * slant * 4), y + jy), ch, font=font, fill=color)
        try:
            bbox = font.getbbox(ch)
            char_w = bbox[2] - bbox[0] if bbox else 10
        except AttributeError:
            char_w = 10
        cx += char_w + r.randint(-1, 1)


def _ink_color(r: random.Random) -> tuple:
    """Return a dark-blue/black ink color with slight variation."""
    base = r.randint(0, 40)
    blue = r.randint(0, 60)
    return (base, base, blue + base)


def _render_handwritten_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    bbox_px: tuple,  # (x, y, w, h) in pixels
    r: random.Random,
    font_size: int = 20,
) -> None:
    """Render text in bbox with per-character jitter and random slant."""
    if not text:
        return
    x, y, w, h = bbox_px
    font = _get_font(font_size, r, handwriting=True)
    ink = _ink_color(r)

    # Could rotate the whole word on another layer, but thats slow. Just wiggle letters.
    _jittered_text(draw, text, x + 2, y + 2, font, r, ink, char_jitter=3)


def _render_checkbox(draw: ImageDraw.ImageDraw, value: str, bbox_px: tuple, r: random.Random) -> None:
    """Draw a checkbox field — box outline + fill/mark."""
    x, y, w, h = bbox_px
    box_size = min(h - 4, 18)
    bx, by = x + 2, y + (h - box_size) // 2
    # draw the box
    draw.rectangle([bx, by, bx + box_size, by + box_size], outline=(80, 80, 80), width=1)
    if value == "checked":
        style = r.choice(["x", "check", "fill"])
        ink = _ink_color(r)
        if style == "x":
            draw.line([bx + 2, by + 2, bx + box_size - 2, by + box_size - 2], fill=ink, width=2)
            draw.line([bx + box_size - 2, by + 2, bx + 2, by + box_size - 2], fill=ink, width=2)
        elif style == "check":
            pts = [(bx + 2, by + box_size // 2), (bx + box_size // 3, by + box_size - 3), (bx + box_size - 2, by + 2)]
            draw.line(pts, fill=ink, width=2)
        else:  # filled circle/scribble
            pad = 3
            draw.ellipse([bx + pad, by + pad, bx + box_size - pad, by + box_size - pad], fill=ink)


def _render_strikethrough_correction(
    draw: ImageDraw.ImageDraw, old_text: str, new_text: str, bbox_px: tuple, r: random.Random, font_size: int = 20
) -> None:
    """Render old text with strikethrough + new text above/below."""
    x, y, w, h = bbox_px
    font = _get_font(font_size, r, handwriting=True)
    ink = _ink_color(r)
    # old text, just a little smaller
    small_font = _get_font(max(10, font_size - 4), r, handwriting=True)
    _jittered_text(draw, old_text, x + 2, y + h // 2, small_font, r, ink)
    # scribble line through it
    try:
        bbox = small_font.getbbox(old_text)
        tw = bbox[2] - bbox[0] if bbox else len(old_text) * 8
    except AttributeError:
        tw = len(old_text) * 8
    mid_y = y + h // 2 + (font_size - 4) // 2
    draw.line([x + 2, mid_y, x + 2 + tw, mid_y], fill=ink, width=2)
    # put the fixed text above
    _jittered_text(draw, new_text, x + 2, y + 2, font, r, ink)


# Drawing the form layout


def render_form(
    template: FormTemplate,
    field_values: dict,  # field_id -> (value, is_blank, is_corrected, original_value)
    r: random.Random,
    font_size: int = 20,
) -> tuple:
    """
    Render a complete form image.
    Returns (PIL.Image, list_of_pixel_bboxes) where pixel_bboxes maps field_id -> (x,y,w,h).
    """
    W, H = template.image_size
    img = Image.new("RGB", (W, H), color=(252, 250, 248))  # off-white paper
    draw = ImageDraw.Draw(img)

    # A tiny bit of paper texture
    arr = np.array(img, dtype=np.int16)
    noise = np.random.RandomState(r.randint(0, 9999)).randint(-4, 4, arr.shape)
    arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr)
    draw = ImageDraw.Draw(img)

    # title
    title_font = _get_font(22)
    draw.text((W // 2 - 200, 12), template.title, font=title_font, fill=(30, 30, 30))
    draw.line([(20, 40), (W - 20, 40)], fill=(160, 160, 160), width=1)

    pixel_bboxes = {}
    for fs in template.fields:
        fx, fy, fw, fh = fs.bbox_frac
        px = int(fx * W)
        py = int(fy * H)
        pw = int(fw * W)
        ph = int(fh * H)
        pixel_bboxes[fs.field_id] = (px, py, pw, ph)

        # field label
        label_font = _get_font(13)
        draw.text((px, py - 14), fs.label + ":", font=label_font, fill=(100, 100, 100))

        # line under the field
        draw.line([(px, py + ph), (px + pw, py + ph)], fill=(180, 180, 180), width=1)

        # write the answer
        val, is_blank, is_corrected, original_value = field_values.get(fs.field_id, ("", True, False, ""))

        if is_blank:
            pass  # leave it blank on purpose
        elif fs.field_type == "checkbox":
            _render_checkbox(draw, val, (px, py, pw, ph), r)
        elif is_corrected:
            # make an older answer thats a little wrong
            old_val = original_value or (val[:-1] if len(val) > 1 else val + "x")
            _render_strikethrough_correction(draw, old_val, val, (px, py, pw, ph), r, font_size)
        else:
            _render_handwritten_text(draw, val, (px, py, pw, ph), r, font_size)

    return img, pixel_bboxes


# Mess up the image a bit


def apply_degradations(img: Image.Image, difficulty: str, r: random.Random) -> Image.Image:
    """Apply degradation effects based on difficulty tier."""
    arr = np.array(img)

    if difficulty == "easy":
        # tiny rotation
        angle = r.uniform(-1.0, 1.0)
        img = img.rotate(angle, fillcolor=(252, 250, 248))
        # bit blurry
        if r.random() < 0.5:
            img = img.filter(ImageFilter.GaussianBlur(radius=r.uniform(0.3, 0.8)))

    elif difficulty == "medium":
        # more rotation
        angle = r.uniform(-5.0, 5.0)
        img = img.rotate(angle, fillcolor=(252, 250, 248))
        # Like a phone pic from a low angle, so warp and shear it a bit.
        img = _perspective(img, r)
        img = _shear(img, r.uniform(-0.03, 0.03), r)
        # lower contrast
        arr = np.array(img, dtype=np.float32)
        arr = arr * r.uniform(0.75, 0.90) + r.uniform(10, 30)
        arr = np.clip(arr, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr)
        # squish it as a jpeg
        from io import BytesIO

        buf = BytesIO()
        img.save(buf, format="JPEG", quality=r.randint(55, 75))
        buf.seek(0)
        img = Image.open(buf).copy()
        # blur it
        img = img.filter(ImageFilter.GaussianBlur(radius=r.uniform(0.5, 1.2)))

    elif difficulty == "hard":
        # really rotate it
        angle = r.uniform(-8.0, 8.0)
        img = img.rotate(angle, fillcolor=(252, 250, 248))
        # shear it
        img = _shear(img, r.uniform(-0.06, 0.06), r)
        # add a shadow gradient
        img = _add_shadow(img, r)
        img = _add_stains(img, r)
        # paper fold lines
        img = _add_fold_lines(img, r)
        # finger gets in the way
        if r.random() < 0.6:
            img = _add_finger(img, r)
        # show-through from the back
        if r.random() < 0.4:
            img = _add_bleedthrough(img, r)
        # super blurry and jpeg'd
        img = img.filter(ImageFilter.GaussianBlur(radius=r.uniform(1.0, 2.5)))
        arr = np.array(img, dtype=np.float32)
        arr = arr * r.uniform(0.65, 0.85) + r.uniform(15, 40)
        arr = np.clip(arr, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr)
        from io import BytesIO

        buf = BytesIO()
        img.save(buf, format="JPEG", quality=r.randint(35, 55))
        buf.seek(0)
        img = Image.open(buf).copy()

    return img


def _shear(img: Image.Image, shear: float, r: random.Random) -> Image.Image:
    """Apply a simple horizontal shear."""
    W, H = img.size
    # PIL affine thing takes (a, b, c, d, e, f)
    # x' = a*x + b*y + c and y' = d*x + e*y + f
    transform = (1, shear, 0, 0, 1, 0)
    return img.transform((W, H), Image.AFFINE, transform, resample=Image.BILINEAR, fillcolor=(252, 250, 248))


def _perspective(img: Image.Image, r: random.Random) -> Image.Image:
    """Apply a small trapezoid warp using Pillow's QUAD transform."""
    W, H = img.size
    dx = r.randint(0, max(2, W // 35))
    dy = r.randint(0, max(2, H // 45))
    # Pillow wants corners in this weird order: top-left then around the page.
    quad = (dx, dy, 0, H, W, H - dy, W - dx, 0)
    return img.transform(
        (W, H), Image.Transform.QUAD, quad, resample=Image.Resampling.BILINEAR, fillcolor=(252, 250, 248)
    )


def _add_stains(img: Image.Image, r: random.Random) -> Image.Image:
    """Add translucent paper stains without obscuring the whole form."""
    W, H = img.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for _ in range(r.randint(1, 3)):
        x = r.randint(0, W)
        y = r.randint(0, H)
        radius = r.randint(max(8, W // 30), max(12, W // 10))
        alpha = r.randint(12, 30)
        color = (125, 93, 57, alpha)
        draw.ellipse((x - radius, y - radius // 2, x + radius, y + radius // 2), fill=color)
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _add_shadow(img: Image.Image, r: random.Random) -> Image.Image:
    """Add a gradient shadow overlay (simulates uneven lighting)."""
    W, H = img.size
    shadow = Image.new("L", (W, H))
    draw = ImageDraw.Draw(shadow)
    direction = r.choice(["left", "right", "top", "bottom"])
    if direction == "left":
        for x in range(W):
            v = int(30 * (1 - x / W))
            draw.line([(x, 0), (x, H)], fill=v)
    elif direction == "right":
        for x in range(W):
            v = int(30 * (x / W))
            draw.line([(x, 0), (x, H)], fill=v)
    elif direction == "top":
        for y in range(H):
            v = int(30 * (1 - y / H))
            draw.line([(0, y), (W, y)], fill=v)
    else:
        for y in range(H):
            v = int(30 * (y / H))
            draw.line([(0, y), (W, y)], fill=v)
    shadow_rgb = Image.merge("RGB", [shadow, shadow, shadow])
    arr = np.array(img, dtype=np.int16) - np.array(shadow_rgb)
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    return Image.fromarray(arr)


def _add_fold_lines(img: Image.Image, r: random.Random) -> Image.Image:
    """Add 1–2 diagonal fold lines."""
    draw = ImageDraw.Draw(img)
    W, H = img.size
    n = r.randint(1, 2)
    for _ in range(n):
        x0, y0 = r.randint(0, W), r.randint(0, H // 3)
        x1, y1 = r.randint(0, W), r.randint(2 * H // 3, H)
        color = (r.randint(150, 200), r.randint(140, 190), r.randint(130, 180))
        draw.line([(x0, y0), (x1, y1)], fill=color, width=r.randint(1, 3))
    return img


def _add_finger(img: Image.Image, r: random.Random) -> Image.Image:
    """Add a semi-transparent corner occlusion (finger/thumb)."""
    W, H = img.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    corner = r.choice(["TL", "TR", "BL", "BR"])
    size_w = r.randint(W // 6, W // 4)
    size_h = r.randint(H // 8, H // 5)
    skin = (r.randint(180, 220), r.randint(140, 180), r.randint(110, 150), 160)
    if corner == "TL":
        draw.ellipse([-size_w // 2, -size_h // 2, size_w, size_h], fill=skin)
    elif corner == "TR":
        draw.ellipse([W - size_w, -size_h // 2, W + size_w // 2, size_h], fill=skin)
    elif corner == "BL":
        draw.ellipse([-size_w // 2, H - size_h, size_w, H + size_h // 2], fill=skin)
    else:
        draw.ellipse([W - size_w, H - size_h, W + size_w // 2, H + size_h // 2], fill=skin)
    base = img.convert("RGBA")
    base = Image.alpha_composite(base, overlay)
    return base.convert("RGB")


def _add_bleedthrough(img: Image.Image, r: random.Random) -> Image.Image:
    """Add faint mirrored ghost text (bleed-through from reverse side)."""
    W, H = img.size
    ghost = img.transpose(Image.FLIP_LEFT_RIGHT)
    arr_ghost = np.array(ghost, dtype=np.float32)
    arr_base = np.array(img, dtype=np.float32)
    alpha = r.uniform(0.05, 0.12)
    blended = arr_base * (1 - alpha) + arr_ghost * alpha
    return Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8))
