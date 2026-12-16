"""Image generation and scene visual resolution (Gemini Nano Banana, local dir, or Pillow fallback)."""

from __future__ import annotations

import base64
import hashlib
import io
import os
import re
import textwrap
from pathlib import Path
from typing import Optional, Set

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .schemas import ChannelConfig, StoryProject, StoryScene


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/calibrib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/calibri.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for font_path in candidates:
        if Path(font_path).exists():
            try:
                return ImageFont.truetype(font_path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_fallback_scene_image(
    scene: StoryScene,
    output_path: Path,
    width: int = 1280,
    height: int = 720,
) -> Path:
    """Create a moody atmospheric fallback card when no AI image or local asset is provided."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{scene.scene_number}:{scene.chapter_title}".encode()).digest()
    r1, g1, b1 = 14 + (digest[0] % 28), 22 + (digest[1] % 34), 38 + (digest[2] % 48)
    r2, g2, b2 = 42 + (digest[3] % 45), 34 + (digest[4] % 40), 58 + (digest[5] % 60)

    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(r1 * (1 - t) + r2 * t)
        g = int(g1 * (1 - t) + g2 * t)
        b = int(b1 * (1 - t) + b2 * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Subtle glowing horizon orb
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    cx = int(width * (0.25 + (digest[6] % 50) / 100.0))
    cy = int(height * 0.42)
    rad = int(min(width, height) * 0.32)
    gdraw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(220, 175, 110, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=48))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    img.save(output_path, format="PNG")
    return output_path


def _find_directory_image(images_dir: Path, scene: StoryScene) -> Optional[Path]:
    if scene.image_file:
        candidate = Path(scene.image_file)
        if not candidate.is_absolute():
            candidate = images_dir / candidate
        if candidate.exists():
            return candidate

    stems = [
        f"scene_{scene.scene_number:02d}",
        f"scene_{scene.scene_number}",
        f"{scene.scene_number:02d}",
        f"{scene.scene_number}",
    ]
    for stem in stems:
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            p = images_dir / f"{stem}{ext}"
            if p.exists():
                return p
    return None


def _generate_image_gemini(
    prompt: str,
    output_path: Path,
    config: ChannelConfig,
) -> Path:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")

    from google import genai

    client = genai.Client(api_key=api_key)
    interaction = client.interactions.create(
        model=config.images.gemini_model,
        input=prompt,
        response_format={
            "type": "image",
            "aspect_ratio": config.images.aspect_ratio,
            "image_size": config.images.image_size,
        },
        store=False,
    )
    if not interaction.output_image or not interaction.output_image.data:
        raise RuntimeError("Gemini image interaction returned no image data.")

    raw = base64.b64decode(interaction.output_image.data)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(raw)
    return output_path


SKIP_MEDIA_TOKENS = (
    "icon",
    "logo",
    "flag",
    "signature",
    "coat_of_arms",
    "locator",
    "diagram",
    "chart",
    "hotel",
    "tourist",
    "parking",
    "plaque",
    "sign_",
    ".svg",
    ".pdf",
)


def _search_wikimedia_urls(query: str, match_terms: list[str]) -> list[str]:
    resp = requests.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "generator": "search",
            "gsrnamespace": 6,
            "gsrsearch": query,
            "gsrlimit": 15,
            "prop": "imageinfo",
            "iiprop": "url|mime|size",
            "iiurlwidth": 1280,
            "format": "json",
        },
        headers={"User-Agent": "YouTubeStoryAutomator/1.0 (https://github.com)"},
        timeout=15,
    )
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {}).values()
    scored: list[tuple[int, str]] = []
    lower_terms = [t.lower() for t in match_terms if len(t) > 2]
    for page in pages:
        title_l = page.get("title", "").lower()
        if any(tok in title_l for tok in SKIP_MEDIA_TOKENS):
            continue
        ii = (page.get("imageinfo") or [{}])[0]
        if ii.get("mime") not in ("image/jpeg", "image/png"):
            continue
        w, h = ii.get("width", 0), ii.get("height", 0)
        if w >= 640 and h >= 360 and w >= h * 0.9:
            url = ii.get("thumburl") or ii.get("url")
            if url:
                score = sum(1 for t in lower_terms if t in title_l)
                scored.append((score, url))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [u for _, u in scored]


MOOD_VISUAL_QUERIES = {
    "mystery": ["ocean storm night", "abandoned lighthouse", "old wooden ship", "misty forest night", "vintage map compass"],
    "history": ["ancient ruins stone", "antique manuscript", "historic harbor ship", "medieval architecture", "old archaeological dig"],
    "scifi": ["deep space nebula", "radio telescope night", "aurora borealis sky", "mountain observatory night", "solar eclipse corona"],
    "calm": ["arctic pack ice", "siberian wilderness", "polar expedition ship", "open ocean waves", "glacier mountain"],
}


def _search_wikipedia_pageimages(query: str) -> list[str]:
    """Fallback to English Wikipedia article lead images when Commons keyword search misses."""
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrlimit": 8,
                "prop": "pageimages",
                "piprop": "thumbnail|original",
                "pithumbsize": 1280,
                "format": "json",
            },
            headers={"User-Agent": "YouTubeStoryAutomator/1.0 (https://github.com)"},
            timeout=15,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {}).values()
        urls: list[str] = []
        for page in pages:
            thumb = page.get("thumbnail") or {}
            orig = page.get("original") or {}
            w = thumb.get("width") or orig.get("width") or 0
            h = thumb.get("height") or orig.get("height") or 0
            url = thumb.get("source") or orig.get("source") or ""
            if url and w >= 600 and h >= 340 and w >= h * 0.85:
                if not any(tok in url.lower() for tok in SKIP_MEDIA_TOKENS):
                    urls.append(url)
        return urls
    except Exception:
        return []


def _fetch_wikimedia_image(
    scene: StoryScene,
    project_title: str,
    output_path: Path,
    used_urls: Set[str],
    width: int = 1280,
    height: int = 720,
    mood: str = "mystery",
) -> bool:
    """Fetch a unique high-res landscape archival/stock photo from Wikimedia Commons or Wikipedia."""
    raw_terms = scene.search_keywords or scene.chapter_title or project_title
    words = [w for w in re.findall(r"[A-Za-z0-9]+", raw_terms) if len(w) > 2]
    title_words = [w for w in re.findall(r"[A-Za-z0-9]+", project_title) if len(w) > 3]

    queries = []
    if len(words) >= 3:
        queries.append(" ".join(words[:3]))
        queries.append(f"{words[0]} {words[1]}")
        queries.append(f"{words[1]} {words[2]}")
    elif len(words) == 2:
        queries.append(" ".join(words))
    elif len(words) == 1:
        queries.append(words[0])
    if len(title_words) >= 2:
        queries.append(" ".join(title_words[:2]))
    if len(words) >= 2:
        queries.append(f"{words[0]} {words[-1]}")
    # Always append thematic fallback queries so scenes don't degrade to blank cards
    queries.extend(MOOD_VISUAL_QUERIES.get(mood, MOOD_VISUAL_QUERIES["mystery"]))

    match_terms = words + title_words[:3]

    for idx_q, q in enumerate(dict.fromkeys(queries)):
        urls: list[str] = []
        try:
            urls.extend(_search_wikimedia_urls(q, match_terms))
        except Exception:
            pass
        if idx_q < 4 and not urls:
            urls.extend(_search_wikipedia_pageimages(q))
        for url in urls:
            if url in used_urls:
                continue
            try:
                img_resp = requests.get(
                    url,
                    headers={"User-Agent": "YouTubeStoryAutomator/1.0 (https://github.com)"},
                    timeout=20,
                )
                img_resp.raise_for_status()
                with Image.open(io.BytesIO(img_resp.content)) as im:
                    im = im.convert("RGB")
                    scale = max(width / im.width, height / im.height)
                    resized = im.resize(
                        (int(im.width * scale), int(im.height * scale)),
                        Image.Resampling.LANCZOS,
                    )
                    left = (resized.width - width) // 2
                    top = (resized.height - height) // 2
                    cropped = resized.crop((left, top, left + width, top + height))
                    cropped = ImageEnhance.Contrast(cropped).enhance(1.08)
                    cropped = ImageEnhance.Color(cropped).enhance(0.95)
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    cropped.save(output_path, format="PNG")
                used_urls.add(url)
                return True
            except Exception:
                continue
    return False


def resolve_scene_images(
    project: StoryProject,
    work_dir: Path,
    config: ChannelConfig,
    images_dir: Optional[Path] = None,
    overwrite: bool = False,
) -> list[Path]:
    """Resolve or generate a 16:9 image file for every scene in the story."""
    out_dir = work_dir / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    resolved: list[Path] = []
    used_urls: Set[str] = set()

    for scene in project.scenes:
        dest = out_dir / f"scene_{scene.scene_number:02d}.png"
        if dest.exists() and not overwrite:
            resolved.append(dest)
            continue

        # 1. Local directory lookup (either explicit images_dir or directory mode)
        if images_dir is not None:
            found = _find_directory_image(images_dir, scene)
            if found is not None:
                with Image.open(found) as im:
                    im.convert("RGB").save(dest, format="PNG")
                resolved.append(dest)
                continue

        # 2. Gemini Nano Banana image generation when configured & key available
        if config.images.provider == "gemini" and os.environ.get("GEMINI_API_KEY"):
            try:
                full_prompt = f"{scene.image_prompt}. Style: {config.images.style_prompt}"
                _generate_image_gemini(full_prompt, dest, config)
                resolved.append(dest)
                continue
            except Exception as exc:
                print(f"      Gemini image fallback to Wikimedia for scene {scene.scene_number}: {exc}")

        # 3. Free-tier Wikimedia Commons + Wikipedia archival/documentary imagery
        if config.images.provider in ("wikimedia", "gemini"):
            ok = _fetch_wikimedia_image(
                scene=scene,
                project_title=project.title,
                output_path=dest,
                used_urls=used_urls,
                width=config.video.width,
                height=config.video.height,
                mood=config.audio_bed.mood,
            )
            if ok:
                resolved.append(dest)
                continue

        # 4. Clean fallback card
        render_fallback_scene_image(
            scene,
            dest,
            width=config.video.width,
            height=config.video.height,
        )
        resolved.append(dest)

    return resolved


MOOD_BADGES = {
    "mystery": ("TRUE MYSTERY", (216, 44, 44), (255, 255, 255)),
    "history": ("LOST HISTORY", (232, 152, 34), (14, 14, 18)),
    "scifi": ("SCIENCE ENIGMA", (42, 156, 224), (255, 255, 255)),
    "calm": ("TRUE SURVIVAL", (46, 178, 120), (12, 16, 18)),
}


def _default_thumb_hook(title: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9']+", title) if len(w) > 2]
    return " ".join(words[:3]).upper() if words else "TRUE STORY"


def create_youtube_thumbnail(
    project: StoryProject,
    hero_image_path: Path,
    output_path: Path,
    custom_thumbnail: Optional[Path] = None,
    mood: str = "mystery",
) -> Path:
    """Create a high-CTR 1280x720 YouTube thumbnail with high contrast, crisp stroke text, and moody vignette."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    src = custom_thumbnail if (custom_thumbnail and custom_thumbnail.exists()) else hero_image_path

    with Image.open(src) as im:
        im = im.convert("RGB")
        target_w, target_h = 1280, 720
        scale = max(target_w / im.width, target_h / im.height)
        resized = im.resize((int(im.width * scale), int(im.height * scale)), Image.Resampling.LANCZOS)
        left = (resized.width - target_w) // 2
        top = (resized.height - target_h) // 2
        canvas = resized.crop((left, top, left + target_w, top + target_h))

    # Vibrant documentary color & contrast punch for small mobile feed legibility
    canvas = ImageEnhance.Brightness(canvas).enhance(0.92)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.32)
    canvas = ImageEnhance.Color(canvas).enhance(1.18)
    canvas = ImageEnhance.Sharpness(canvas).enhance(1.25)

    overlay = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    # Subtle dark scrim focused in lower 45% so upper visual subject stays bright & clear
    for y in range(380, 720):
        alpha = int(240 * ((y - 380) / 340) ** 1.1)
        odraw.line([(0, y), (1280, y)], fill=(6, 8, 14, alpha))
    # Faint top-left dark vignette behind badge
    for y in range(0, 150):
        alpha = int(110 * (1.0 - y / 150))
        odraw.line([(0, y), (520, y)], fill=(6, 8, 14, alpha))

    composed = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(composed)
    badge_font = _load_font(28, bold=True)

    badge_text, badge_color, badge_fg = MOOD_BADGES.get(mood, MOOD_BADGES["mystery"])
    bb = draw.textbbox((0, 0), badge_text, font=badge_font)
    bw = (bb[2] - bb[0]) + 44
    draw.rounded_rectangle([54, 46, 54 + bw, 100], radius=10, fill=badge_color)
    draw.text((76, 57), badge_text, font=badge_font, fill=badge_fg)

    hook_raw = (project.thumbnail_text or "").strip() or _default_thumb_hook(project.title)
    hook_text = " ".join(hook_raw.upper().split()[:4])

    title_font = _load_font(86, bold=True)
    lines = textwrap.wrap(hook_text, width=16)
    for font_size, wrap_w in ((98, 13), (84, 17), (72, 21)):
        cand_font = _load_font(font_size, bold=True)
        cand_lines = textwrap.wrap(hook_text, width=wrap_w)
        if len(cand_lines) <= 2:
            title_font = cand_font
            lines = cand_lines
            break

    line_h = int(title_font.size * 1.12) if hasattr(title_font, "size") else 96
    y_pos = 720 - 52 - len(lines) * line_h
    for idx, line in enumerate(lines[:2]):
        color = (255, 208, 64) if idx == len(lines[:2]) - 1 and len(lines[:2]) > 1 else (255, 255, 255)
        draw.text(
            (54, y_pos),
            line,
            font=title_font,
            fill=color,
            stroke_width=6,
            stroke_fill=(8, 10, 14),
        )
        y_pos += line_h

    composed.save(output_path, format="PNG")
    return output_path
