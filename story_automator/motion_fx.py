"""Script-matched local 2.5D motion & atmospheric FX animation engine (Pillow + FFmpeg)."""

from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path
from typing import Dict, List

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .schemas import ChannelConfig, StoryScene


def ensure_fx_assets(assets_dir: Path, width: int, height: int) -> Dict[str, Path]:
    """Create reusable transparent RGBA effect textures for FFmpeg compositing."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    paths: Dict[str, Path] = {}

    # 1. Seamless diagonal rain tile (width x height*2)
    rain_path = assets_dir / "rain_tile.png"
    if not rain_path.exists():
        rng = random.Random(101)
        im = Image.new("RGBA", (width, height * 2), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        for _ in range(420):
            x = rng.randint(0, width - 1)
            y = rng.randint(0, height * 2 - 1)
            length = rng.randint(22, 48)
            alpha = rng.randint(45, 115)
            dx = int(length * 0.18)
            for dy_wrap in (0, -height * 2, height * 2):
                draw.line(
                    [(x, y + dy_wrap), (x - dx, y + length + dy_wrap)],
                    fill=(210, 228, 255, alpha),
                    width=1,
                )
        im.save(rain_path, format="PNG")
    paths["rain"] = rain_path

    # 2. Seamless drifting sea-fog / cloud layer (width*2 x height)
    fog_path = assets_dir / "fog_tile.png"
    if not fog_path.exists():
        rng = random.Random(202)
        im = Image.new("RGBA", (width * 2, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        for _ in range(55):
            cx = rng.randint(0, width * 2)
            cy = rng.randint(int(height * 0.25), int(height * 0.92))
            rx = rng.randint(180, 380)
            ry = rng.randint(45, 110)
            alpha = rng.randint(18, 36)
            for wrap_x in (0, -width * 2, width * 2):
                draw.ellipse(
                    [cx - rx + wrap_x, cy - ry, cx + rx + wrap_x, cy + ry],
                    fill=(205, 218, 232, alpha),
                )
        im = im.filter(ImageFilter.GaussianBlur(radius=38))
        im.save(fog_path, format="PNG")
    paths["fog"] = fog_path

    # 3. Seamless floating dust motes / embers tile (width x height*2)
    dust_path = assets_dir / "dust_tile.png"
    if not dust_path.exists():
        rng = random.Random(303)
        im = Image.new("RGBA", (width, height * 2), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        for _ in range(130):
            x = rng.randint(20, width - 20)
            y = rng.randint(20, height * 2 - 20)
            r = rng.randint(2, 5)
            alpha = rng.randint(45, 130)
            draw.ellipse([x - r, y - r, x + r, y + r], fill=(255, 224, 168, alpha))
        im = im.filter(ImageFilter.GaussianBlur(radius=1.5))
        im.save(dust_path, format="PNG")
    paths["dust"] = dust_path

    # 4. Billowing smoke puff sprite (256x256)
    smoke_path = assets_dir / "smoke_puff.png"
    if not smoke_path.exists():
        rng = random.Random(404)
        im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        for _ in range(14):
            cx = rng.randint(70, 186)
            cy = rng.randint(70, 186)
            r = rng.randint(32, 62)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(55, 62, 74, 48))
        im = im.filter(ImageFilter.GaussianBlur(radius=22))
        im.save(smoke_path, format="PNG")
    paths["smoke"] = smoke_path

    # 5. Seabird silhouette sprite (96x48)
    bird_path = assets_dir / "bird_silhouette.png"
    if not bird_path.exists():
        im = Image.new("RGBA", (96, 48), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        # Graceful curved gull wings
        draw.line([(8, 28), (28, 14), (48, 24), (68, 12), (88, 24)], fill=(22, 26, 34, 210), width=4)
        draw.ellipse([43, 21, 53, 28], fill=(22, 26, 34, 220))
        im = im.filter(ImageFilter.GaussianBlur(radius=0.6))
        im.save(bird_path, format="PNG")
    paths["bird"] = bird_path

    # 6. Glowing red distress flare sprite (180x180)
    flare_path = assets_dir / "flare_orb.png"
    if not flare_path.exists():
        im = Image.new("RGBA", (180, 180), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        draw.ellipse([20, 20, 160, 160], fill=(255, 55, 35, 70))
        draw.ellipse([52, 52, 128, 128], fill=(255, 115, 65, 150))
        draw.ellipse([76, 76, 104, 104], fill=(255, 245, 220, 245))
        im = im.filter(ImageFilter.GaussianBlur(radius=8))
        im.save(flare_path, format="PNG")
    paths["flare"] = flare_path

    # 7. Warm flickering lantern glow overlay (width x height)
    lantern_path = assets_dir / "lantern_glow.png"
    if not lantern_path.exists():
        im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        cx, cy = int(width * 0.48), int(height * 0.45)
        for scale, alpha in [(0.52, 26), (0.34, 42), (0.18, 60)]:
            rx, ry = int(width * scale), int(height * scale * 1.15)
            draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(255, 182, 72, alpha))
        im = im.filter(ImageFilter.GaussianBlur(radius=45))
        im.save(lantern_path, format="PNG")
    paths["lantern_flicker"] = lantern_path

    # 8. Sweeping lighthouse beam cone (width*2 x height)
    beam_path = assets_dir / "light_beam.png"
    if not beam_path.exists():
        bw, bh = width * 2, height
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        ox, oy = bw // 2, bh // 2
        # Twin opposite volumetric light cones radiating from center (ox, oy)
        draw.polygon(
            [(ox, oy - 6), (bw, oy - 190), (bw, oy + 190), (ox, oy + 6)],
            fill=(255, 244, 198, 95),
        )
        draw.polygon(
            [(ox, oy - 6), (0, oy - 140), (0, oy + 140), (ox, oy + 6)],
            fill=(255, 244, 198, 52),
        )
        draw.ellipse([ox - 24, oy - 24, ox + 24, oy + 24], fill=(255, 250, 220, 200))
        im = im.filter(ImageFilter.GaussianBlur(radius=18))
        im.save(beam_path, format="PNG")
    paths["lighthouse_beam"] = beam_path

    # 9. White crashing sea-spray burst texture (width x height)
    spray_path = assets_dir / "spray_burst.png"
    if not spray_path.exists():
        rng = random.Random(505)
        im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        for _ in range(190):
            x = rng.randint(int(width * 0.15), int(width * 0.92))
            y = rng.randint(int(height * 0.38), int(height * 0.96))
            r = rng.randint(4, 24)
            alpha = rng.randint(25, 85)
            draw.ellipse([x - r, y - r, x + r, y + r], fill=(235, 245, 255, alpha))
        im = im.filter(ImageFilter.GaussianBlur(radius=9))
        im.save(spray_path, format="PNG")
    paths["spray"] = spray_path

    return paths


def infer_motion_effects(scene: StoryScene) -> List[str]:
    """Choose script-matched motion effects automatically if none were explicitly listed."""
    if scene.motion_effects:
        return list(dict.fromkeys(scene.motion_effects))

    text = f"{scene.chapter_title} {scene.narration} {scene.image_prompt}".lower()
    effects: List[str] = []

    if any(k in text for k in ("rain", "storm", "gale", "squall")):
        effects.append("rain")
    if any(k in text for k in ("fog", "mist", "cloud", "shrouded", "twilight")):
        effects.append("fog")
    if any(k in text for k in ("steamship", "swell", "ship", "tender", "vessel", "boat")):
        effects.append("ship_bob")
    if any(k in text for k in ("smoke", "steamship")):
        effects.append("smoke")
    if any(k in text for k in ("seabird", "bird", "gull")):
        effects.append("birds")
    if "flare" in text:
        effects.append("flare")
    if any(k in text for k in ("lantern", "lamp", "hearth", "logbook", "candle")):
        effects.append("lantern_flicker")
    if any(k in text for k in ("kitchen", "watchroom", "staircase", "lens", "logbook")):
        effects.append("dust")
    if any(k in text for k in ("wave", "spray", "surf", "crash", "rogue", "foam")):
        effects.append("spray")
    if any(k in text for k in ("rogue wave", "violent", "smashed", "twisted")):
        effects.append("camera_shake")
    if any(k in text for k in ("beam", "dusk", "cutting gently", "beacon")):
        effects.append("lighthouse_beam")

    if not effects:
        effects = ["fog", "dust"]
    return effects[:4]


def _load_ui_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_chapter_card_png(
    scene: StoryScene,
    output_path: Path,
) -> Path:
    """Create a sleek translucent lower-third chapter card PNG for smooth slide overlay."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    label = f"CHAPTER {scene.scene_number:02d}"
    title = scene.chapter_title.upper()

    f_label = _load_ui_font(15, bold=True)
    f_title = _load_ui_font(22, bold=True)

    dummy = Image.new("RGBA", (10, 10))
    ddraw = ImageDraw.Draw(dummy)
    tb_title = ddraw.textbbox((0, 0), title, font=f_title)
    card_w = max(320, min(680, (tb_title[2] - tb_title[0]) + 56))
    card_h = 74

    card = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle([0, 0, card_w - 1, card_h - 1], radius=8, fill=(10, 14, 22, 205), outline=(212, 148, 48, 120), width=1)
    draw.rounded_rectangle([0, 0, 7, card_h - 1], radius=3, fill=(224, 160, 56, 245))
    draw.text((22, 11), label, font=f_label, fill=(232, 180, 88, 255))
    draw.text((22, 34), title, font=f_title, fill=(248, 248, 252, 255))
    card.save(output_path, format="PNG")
    return output_path


def render_motion_fx_clip(
    image_path: Path,
    output_clip: Path,
    scene: StoryScene,
    video_duration: float,
    config: ChannelConfig,
    fx_assets_dir: Path,
) -> float:
    """Render a richly animated 2.5D video clip matching the scene's script cues."""
    vcfg = config.video
    w, h, fps = vcfg.width, vcfg.height, vcfg.fps
    frames = max(2, int(round(video_duration * fps)))
    fx_paths = ensure_fx_assets(fx_assets_dir, w, h)
    effects = infer_motion_effects(scene)

    inputs = ["-loop", "1", "-t", f"{video_duration:.3f}", "-i", str(image_path.resolve())]
    filter_steps: List[str] = []

    # Step 1: Base Ken Burns + optional ship bob or storm shake
    max_zoom = vcfg.ken_burns_zoom
    delta = max(0.03, max_zoom - 1.0)
    up_w, up_h = w * 2, h * 2

    if scene.camera_motion == "zoom_out":
        zp = (
            f"zoompan=z='max({max_zoom:.3f}-(on/{frames})*{delta:.4f},1.0)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        )
    elif scene.camera_motion == "pan_right":
        zp = (
            f"zoompan=z='{max_zoom:.3f}':"
            f"x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)'"
        )
    elif scene.camera_motion == "pan_left":
        zp = (
            f"zoompan=z='{max_zoom:.3f}':"
            f"x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)'"
        )
    else:
        zp = (
            f"zoompan=z='min(1.0+(on/{frames})*{delta:.4f},{max_zoom:.3f})':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        )

    base_chain = (
        f"[0:v]scale={up_w}:{up_h}:force_original_aspect_ratio=increase,"
        f"crop={up_w}:{up_h},"
        f"{zp}:d={frames}:s={w}x{h}:fps={fps},"
        f"format=rgba"
    )

    if "ship_bob" in effects:
        # Subtle oceanic swell sway + crop back to exact W x H
        base_chain += (
            f",scale={int(w * 1.06)}:{int(h * 1.06)},"
            f"rotate='0.013*sin(2*PI*t/3.8)':fillcolor=black,"
            f"crop={w}:{h}:(iw-{w})/2:(ih-{h})/2 + 6*sin(2*PI*t/2.9)"
        )
    elif "camera_shake" in effects:
        base_chain += (
            f",scale={int(w * 1.05)}:{int(h * 1.05)},"
            f"crop={w}:{h}:(iw-{w})/2 + 6*sin(11*t):(ih-{h})/2 + 5*cos(13*t)"
        )
    elif "water_shimmer" in effects:
        base_chain += (
            f",scale={int(w * 1.08)}:{int(h * 1.08)},"
            f"crop={w}:{h}:(iw-{w})/2 + 4*sin(1.4*t):(ih-{h})/2 + 3*cos(1.1*t)"
        )

    filter_steps.append(f"{base_chain}[base0]")
    cur_label = "base0"
    in_idx = 1

    def add_loop_image(key: str) -> int:
        nonlocal in_idx
        inputs.extend(["-loop", "1", "-t", f"{video_duration:.3f}", "-i", str(fx_paths[key].resolve())])
        idx = in_idx
        in_idx += 1
        return idx

    # Step 2: Script-matched dynamic atmospheric & scene overlays
    if "fog" in effects:
        idx = add_loop_image("fog")
        out = f"v{idx}"
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba,scroll=h=0.0009:v=0.0,crop={w}:{h}:0:0[{idx}fog];"
            f"[{cur_label}][{idx}fog]overlay=0:0:shortest=1[{out}]"
        )
        cur_label = out

    if "spray" in effects:
        idx = add_loop_image("spray")
        out = f"v{idx}"
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba[{idx}sp];"
            f"[{cur_label}][{idx}sp]overlay=x='18*sin(2.5*t)':y='18-24*abs(sin(1.1*t))':shortest=1[{out}]"
        )
        cur_label = out

    if "smoke" in effects:
        idx = add_loop_image("smoke")
        out = f"v{idx}"
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba[{idx}smk];"
            f"[{cur_label}][{idx}smk]overlay=x='{int(w * 0.28)}-95*mod(t*0.16,1)':y='{int(h * 0.24)}-150*mod(t*0.16,1)':shortest=1[{out}]"
        )
        cur_label = out

    if "birds" in effects:
        idx = add_loop_image("bird")
        out = f"v{idx}"
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba,scale=64:32[{idx}b1];"
            f"[{cur_label}][{idx}b1]overlay=x='mod(t*55,{w + 160})-80':y='{int(h * 0.22)}+22*sin(2.2*t)':shortest=1[{out}]"
        )
        cur_label = out

    if "flare" in effects:
        idx = add_loop_image("flare")
        out = f"v{idx}"
        # Arcing red distress flare rising from ship toward overcast sky
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba[{idx}fl];"
            f"[{cur_label}][{idx}fl]overlay="
            f"x='{int(w * 0.42)}+120*mod(t*0.13,1)':"
            f"y='{int(h * 0.54)}-310*sin(PI*mod(t*0.13,1))':shortest=1[{out}]"
        )
        cur_label = out

    if "lantern_flicker" in effects:
        idx = add_loop_image("lantern_flicker")
        out = f"v{idx}"
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba[{idx}lt];"
            f"[{cur_label}][{idx}lt]overlay=x='10*sin(5.1*t)':y='8*cos(6.3*t)':shortest=1,"
            f"eq=brightness='0.035*sin(6.8*t)*cos(3.9*t)':eval=frame[{out}]"
        )
        cur_label = out

    if "lighthouse_beam" in effects:
        idx = add_loop_image("lighthouse_beam")
        out = f"v{idx}"
        # Rotating sweeping beacon centered on the lighthouse lantern
        cx = int(w * 0.38)
        cy = int(h * 0.23)
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba,rotate='0.18*sin(0.85*t)':ow={w * 2}:oh={h}:fillcolor=none[{idx}bm];"
            f"[{cur_label}][{idx}bm]overlay=x='{cx}-{w}':y='{cy}-{h // 2}':shortest=1[{out}]"
        )
        cur_label = out

    if "dust" in effects:
        idx = add_loop_image("dust")
        out = f"v{idx}"
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba,scroll=v=0.0018:h=0.0005,crop={w}:{h}:0:0[{idx}dst];"
            f"[{cur_label}][{idx}dst]overlay=0:0:shortest=1[{out}]"
        )
        cur_label = out

    if "rain" in effects:
        idx = add_loop_image("rain")
        out = f"v{idx}"
        filter_steps.append(
            f"[{idx}:v]fps={fps},format=rgba,scroll=v=-0.045:h=0.008,crop={w}:{h}:0:0[{idx}rn];"
            f"[{cur_label}][{idx}rn]overlay=0:0:shortest=1[{out}]"
        )
        cur_label = out

    # Step 3: Vignette + animated Chapter Lower-Third card (0.0s -> 4.4s)
    filter_steps.append(f"[{cur_label}]vignette=PI/6[vpre]")
    final_label = "vpre"
    if vcfg.chapter_cards:
        card_path = render_chapter_card_png(
            scene,
            fx_assets_dir / f"chapter_card_{scene.scene_number:02d}.png",
        )
        card_idx = in_idx
        inputs.extend(["-loop", "1", "-t", f"{video_duration:.3f}", "-i", str(card_path.resolve())])
        in_idx += 1
        slide_x = (
            "if(lt(t,0.45),-700+744*(t/0.45),"
            "if(lt(t,3.95),44,"
            "if(lt(t,4.45),44-744*((t-3.95)/0.50),-800)))"
        )
        filter_steps.append(
            f"[{card_idx}:v]fps={fps},format=rgba[{card_idx}card];"
            f"[vpre][{card_idx}card]overlay=x='{slide_x}':y=42:shortest=1:enable='between(t,0,4.5)'[vcard]"
        )
        final_label = "vcard"

    filter_steps.append(f"[{final_label}]format=yuv420p[vfinal]")

    output_clip.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filter_steps),
        "-map",
        "[vfinal]",
        "-t",
        f"{video_duration:.3f}",
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        vcfg.preset,
        "-crf",
        str(vcfg.crf),
        "-an",
        str(output_clip),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"Motion-FX render failed for scene {scene.scene_number}:\n{proc.stderr[-1500:]}")
    return video_duration
