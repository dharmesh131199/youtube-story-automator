"""Scene video generation & animation providers (Gemini Omni 1.2 Flash, local MP4 dir, Motion-FX)."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Optional

import imageio_ffmpeg

from .motion_fx import render_chapter_card_png, render_motion_fx_clip
from .schemas import ChannelConfig, StoryScene


def probe_duration(path: Path) -> float:
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not match:
        raise RuntimeError(f"Could not determine duration of {path}:\n{proc.stderr[-500:]}")
    return int(match.group(1)) * 3600.0 + int(match.group(2)) * 60.0 + float(match.group(3))


def _find_directory_video(videos_dir: Path, scene: StoryScene) -> Optional[Path]:
    if scene.video_file:
        p = Path(scene.video_file)
        if not p.is_absolute():
            p = videos_dir / p
        if p.exists():
            return p

    stems = [
        f"scene_{scene.scene_number:02d}",
        f"scene_{scene.scene_number}",
        f"{scene.scene_number:02d}",
        f"{scene.scene_number}",
    ]
    for stem in stems:
        for ext in (".mp4", ".mov", ".webm", ".mkv"):
            p = videos_dir / f"{stem}{ext}"
            if p.exists():
                return p
    return None


def _conform_video_clip(
    raw_video: Path,
    output_clip: Path,
    scene: StoryScene,
    target_duration: float,
    config: ChannelConfig,
    fx_assets_dir: Path,
) -> float:
    """Conform any AI/stock video clip to exact target dimensions, fps, duration, and chapter card."""
    vcfg = config.video
    src_dur = probe_duration(raw_video)
    output_clip.parent.mkdir(parents=True, exist_ok=True)

    inputs = []
    # If the source clip is shorter than the scene narration, loop seamlessly via stream_loop
    if src_dur + 0.1 < target_duration:
        inputs.extend(["-stream_loop", "-1", "-i", str(raw_video.resolve())])
    else:
        inputs.extend(["-i", str(raw_video.resolve())])

    vf = (
        f"[0:v]scale={vcfg.width}:{vcfg.height}:force_original_aspect_ratio=increase,"
        f"crop={vcfg.width}:{vcfg.height},fps={vcfg.fps},vignette=PI/6[vbase]"
    )
    filters = [vf]
    final_label = "vbase"

    if vcfg.chapter_cards:
        card_path = render_chapter_card_png(
            scene,
            fx_assets_dir / f"chapter_card_{scene.scene_number:02d}.png",
        )
        inputs.extend(["-loop", "1", "-t", f"{target_duration:.3f}", "-i", str(card_path.resolve())])
        slide_x = (
            "if(lt(t,0.45),-700+744*(t/0.45),"
            "if(lt(t,3.95),44,"
            "if(lt(t,4.45),44-744*((t-3.95)/0.50),-800)))"
        )
        filters.append(
            f"[1:v]fps={vcfg.fps},format=rgba[card];"
            f"[vbase][card]overlay=x='{slide_x}':y=42:shortest=1:enable='between(t,0,4.5)'[vcard]"
        )
        final_label = "vcard"

    filters.append(f"[{final_label}]format=yuv420p[vout]")

    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        "-t",
        f"{target_duration:.3f}",
        "-r",
        str(vcfg.fps),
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
        raise RuntimeError(f"Failed conforming video {raw_video.name}:\n{proc.stderr[-1200:]}")
    return target_duration


def _upload_and_wait(client, file_path: Path) -> tuple[str, str]:
    uploaded = client.files.upload(file=str(file_path))
    name = uploaded.name
    for _ in range(60):
        meta = client.files.get(name=name)
        state = getattr(meta, "state", None)
        state_str = getattr(state, "name", str(state))
        if state_str == "ACTIVE":
            uri = meta.uri
            mime = getattr(meta, "mime_type", "image/png")
            return uri, mime
        if state_str == "FAILED":
            raise RuntimeError(f"File upload failed processing: {name}")
        time.sleep(2)
    raise TimeoutError(f"Timed out waiting for uploaded file {name} to become ACTIVE.")


def _run_omni_interaction_and_poll(client, create_kwargs: dict, scene_num: int):
    """Submit a Gemini Omni 1.2 Flash job asynchronously and poll until completion."""
    create_kwargs["background"] = True
    interaction = client.interactions.create(**create_kwargs)
    iid = getattr(interaction, "id", None)
    if not iid:
        raise RuntimeError(f"Gemini Omni returned no interaction id for scene {scene_num}.")

    for _ in range(180):  # up to 15 minutes at 5s interval
        status = getattr(interaction, "status", None)
        if status == "completed":
            return interaction
        if status in ("failed", "cancelled", "incomplete"):
            errs = getattr(interaction, "errors", None) or getattr(interaction, "error", None)
            raise RuntimeError(f"Gemini Omni job {status} for scene {scene_num}: {errs}")
        time.sleep(5)
        interaction = client.interactions.get(iid)

    raise TimeoutError(f"Timed out waiting for Gemini Omni scene {scene_num} ({iid}).")


def _generate_gemini_omni_video(
    scene: StoryScene,
    image_path: Optional[Path],
    raw_output_mp4: Path,
    target_duration: float,
    config: ChannelConfig,
) -> Path:
    """Generate an animated AI video clip (15s, or extended up to 30s) via Gemini Omni 1.2 Flash."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set for Gemini Omni video generation.")

    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(api_version="v1beta", timeout=120_000),
    )

    action_prompt = (scene.video_prompt or scene.image_prompt).strip()
    input_parts = []
    if config.video.use_image_first_frame and image_path and image_path.exists():
        uri, mime = _upload_and_wait(client, image_path)
        input_parts.append({"type": "image", "uri": uri, "mime_type": mime})
        prompt_text = (
            f"Use this image as the starting frame. Animate the scene naturally in a single continuous shot: "
            f"{action_prompt}. No dialogue, no text overlays."
        )
    else:
        prompt_text = (
            f"Cinematic continuous animated scene matching this story beat: {action_prompt}. "
            f"Rich lighting, fluid motion, no dialogue, no text overlays."
        )

    input_parts.append({"type": "text", "text": prompt_text})

    first_dur = 15 if target_duration >= 13.0 else max(3, min(15, int(round(target_duration))))
    interaction = _run_omni_interaction_and_poll(
        client,
        {
            "model": config.video.gemini_model,
            "input": input_parts,
            "response_format": {
                "type": "video",
                "delivery": "uri",
                "aspect_ratio": "16:9",
                "resolution": config.video.gemini_resolution,
                "duration": f"{first_dur}s",
            },
        },
        scene.scene_number,
    )

    # Extend seamlessly up to 30s if the scene narration is longer than 15.5s
    if target_duration > 15.5 and getattr(interaction, "id", None):
        ext_sec = max(3, min(10, int(round(target_duration - 15.0))))
        interaction = _run_omni_interaction_and_poll(
            client,
            {
                "model": config.video.gemini_model,
                "previous_interaction_id": interaction.id,
                "input": [
                    {
                        "type": "text",
                        "text": f"Extend this video smoothly, continuing the motion and atmosphere: {action_prompt}.",
                    }
                ],
                "response_format": {
                    "type": "video",
                    "delivery": "uri",
                    "resolution": config.video.gemini_resolution,
                    "duration": f"{ext_sec}s",
                },
            },
            scene.scene_number,
        )

    out_vid = getattr(interaction, "output_video", None)
    if not out_vid or not getattr(out_vid, "uri", None):
        raise RuntimeError(f"Gemini Omni returned no video for scene {scene.scene_number}.")

    raw_output_mp4.parent.mkdir(parents=True, exist_ok=True)
    raw_bytes = client.files.download(file=out_vid.uri)
    raw_output_mp4.write_bytes(raw_bytes)
    return raw_output_mp4


def _render_ken_burns_only(
    image_path: Path,
    output_clip: Path,
    scene: StoryScene,
    video_duration: float,
    config: ChannelConfig,
) -> float:
    vcfg = config.video
    w, h, fps = vcfg.width, vcfg.height, vcfg.fps
    frames = max(2, int(round(video_duration * fps)))
    delta = max(0.02, vcfg.ken_burns_zoom - 1.0)
    up_w, up_h = w * 2, h * 2

    if scene.camera_motion == "zoom_out":
        zp = f"zoompan=z='max({vcfg.ken_burns_zoom:.3f}-(on/{frames})*{delta:.4f},1.0)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    elif scene.camera_motion == "pan_right":
        zp = f"zoompan=z='{vcfg.ken_burns_zoom:.3f}':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)'"
    elif scene.camera_motion == "pan_left":
        zp = f"zoompan=z='{vcfg.ken_burns_zoom:.3f}':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)'"
    else:
        zp = f"zoompan=z='min(1.0+(on/{frames})*{delta:.4f},{vcfg.ken_burns_zoom:.3f})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"

    vf = (
        f"scale={up_w}:{up_h}:force_original_aspect_ratio=increase,crop={up_w}:{up_h},"
        f"{zp}:d={frames}:s={w}x{h}:fps={fps},vignette=PI/6,format=yuv420p"
    )
    output_clip.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        "-i",
        str(image_path.resolve()),
        "-vf",
        vf,
        "-t",
        f"{video_duration:.3f}",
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
        raise RuntimeError(f"Ken Burns render failed:\n{proc.stderr[-1200:]}")
    return video_duration


def produce_scene_video_clip(
    scene: StoryScene,
    image_path: Path,
    output_clip: Path,
    video_duration: float,
    work_dir: Path,
    config: ChannelConfig,
    videos_dir: Optional[Path] = None,
    overwrite: bool = False,
) -> float:
    """Produce an animated MP4 video clip (no audio) for one scene."""
    if output_clip.exists() and not overwrite:
        return probe_duration(output_clip)

    fx_assets_dir = work_dir / "fx_assets"

    # 1. Pre-rendered MP4 directory (if provided)
    if videos_dir is not None:
        found_vid = _find_directory_video(videos_dir, scene)
        if found_vid is not None:
            return _conform_video_clip(found_vid, output_clip, scene, video_duration, config, fx_assets_dir)

    # 2. Gemini Omni 1.2 Flash true AI video generation
    if config.video.provider == "gemini-omni" and os.environ.get("GEMINI_API_KEY"):
        raw_ai_vid = work_dir / "ai_videos" / f"scene_{scene.scene_number:02d}_raw.mp4"
        if not raw_ai_vid.exists() or overwrite:
            _generate_gemini_omni_video(
                scene=scene,
                image_path=image_path,
                raw_output_mp4=raw_ai_vid,
                target_duration=video_duration,
                config=config,
            )
        return _conform_video_clip(raw_ai_vid, output_clip, scene, video_duration, config, fx_assets_dir)

    # 3. Local script-matched 2.5D motion-fx engine
    if config.video.provider in ("motion-fx", "gemini-omni", "directory"):
        return render_motion_fx_clip(
            image_path=image_path,
            output_clip=output_clip,
            scene=scene,
            video_duration=video_duration,
            config=config,
            fx_assets_dir=fx_assets_dir,
        )

    # 4. Simple Ken Burns fallback
    return _render_ken_burns_only(image_path, output_clip, scene, video_duration, config)
