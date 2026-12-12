"""FFmpeg video composition: animated scene clips, xfade transitions, subtitles, and audio mixing."""

from __future__ import annotations

import platform
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import imageio_ffmpeg

from PIL import Image, ImageDraw, ImageFont

from .audio_bed import generate_ambient_bed
from .motion_fx import ensure_fx_assets, _load_ui_font
from .schemas import ChannelConfig, StoryProject
from .video_provider import produce_scene_video_clip


@dataclass
class SceneRenderInfo:
    scene_number: int
    chapter_title: str
    start_seconds: float
    duration_seconds: float
    clip_path: Path


def get_ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_media_duration(path: Path) -> float:
    """Measure exact media duration in seconds using ffmpeg stderr output."""
    cmd = [get_ffmpeg_exe(), "-i", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not match:
        raise RuntimeError(f"Could not determine duration of {path}:\n{proc.stderr[-500:]}")
    hours, minutes, seconds = int(match.group(1)), int(match.group(2)), float(match.group(3))
    return hours * 3600.0 + minutes * 60.0 + seconds


def format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_youtube_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _pad_scene_audio(audio_path: Path, out_audio: Path, target_dur: float) -> Path:
    """Pad/trim a single scene voiceover segment to exact target_dur in consistent stereo AAC."""
    out_audio.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        get_ffmpeg_exe(),
        "-y",
        "-i",
        str(audio_path.resolve()),
        "-af",
        f"aresample=44100,aformat=channel_layouts=stereo,apad=pad_dur=2.0,atrim=0:{target_dur:.3f}",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(out_audio.resolve()),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"Audio padding failed for {audio_path.name}:\n{proc.stderr[-800:]}")
    return out_audio


def _xfade_video_clips(
    render_infos: List[SceneRenderInfo],
    output_video: Path,
    xfade_dur: float,
    config: ChannelConfig,
) -> Path:
    """Join scene video clips with smooth xfade cross-dissolves aligned to scene timestamps."""
    vcfg = config.video
    if len(render_infos) == 1 or xfade_dur <= 0.0:
        concat_file = output_video.parent / "video_concat.txt"
        concat_file.write_text(
            "\n".join(f"file '{r.clip_path.resolve().as_posix()}'" for r in render_infos) + "\n",
            encoding="utf-8",
        )
        cmd = [
            get_ffmpeg_exe(),
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file.resolve()),
            "-c",
            "copy",
            str(output_video.resolve()),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"Video concat failed:\n{proc.stderr[-1200:]}")
        return output_video

    inputs: List[str] = []
    filter_parts: List[str] = []
    for idx, info in enumerate(render_infos):
        inputs.extend(["-i", str(info.clip_path.resolve())])
        filter_parts.append(f"[{idx}:v]settb=AVTB,fps={vcfg.fps}[n{idx}]")

    cur = "n0"
    for idx in range(1, len(render_infos)):
        # Scene idx starts at render_infos[idx].start_seconds
        offset = render_infos[idx].start_seconds
        out = f"xf{idx}" if idx < len(render_infos) - 1 else "vout"
        filter_parts.append(
            f"[{cur}][n{idx}]xfade=transition=fade:duration={xfade_dur:.3f}:offset={offset:.3f}[{out}]"
        )
        cur = out

    cmd = [
        get_ffmpeg_exe(),
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[vout]",
        "-c:v",
        "libx264",
        "-preset",
        vcfg.preset,
        "-crf",
        str(vcfg.crf),
        "-pix_fmt",
        "yuv420p",
        "-an",
        str(output_video.resolve()),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg xfade join failed:\n{proc.stderr[-1500:]}")
    return output_video


def compose_full_video(
    project: StoryProject,
    scene_assets: List[Tuple[Path, Path, float, List[Tuple[float, float, str]]]],
    work_dir: Path,
    output_dir: Path,
    config: ChannelConfig,
    videos_dir: Optional[Path] = None,
    overwrite: bool = False,
) -> Tuple[Path, Path, Path, List[SceneRenderInfo]]:
    """Assemble animated scene clips, cross-dissolves, voiceover, subtitles, and ambient score."""
    clips_dir = work_dir / "animated_clips"
    aud_seg_dir = work_dir / "audio_segments"
    clips_dir.mkdir(parents=True, exist_ok=True)
    aud_seg_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    xfade_dur = max(0.0, config.video.crossfade_seconds)
    render_infos: List[SceneRenderInfo] = []
    padded_audio_paths: List[Path] = []
    all_srt_entries: List[str] = []
    srt_idx = 1
    current_start = 0.0
    n_scenes = len(project.scenes)

    # Pre-generate shared FX overlay textures before parallel scene rendering
    ensure_fx_assets(work_dir / "fx_assets", config.video.width, config.video.height)

    scene_tasks = []
    for i, (scene, (img_path, aud_path, aud_dur, cues)) in enumerate(zip(project.scenes, scene_assets)):
        seg_dur = aud_dur + config.video.scene_pause_seconds
        vid_dur = seg_dur + (xfade_dur if i < n_scenes - 1 else 0.0)
        clip_path = clips_dir / f"scene_{scene.scene_number:02d}.mp4"
        padded_aud = aud_seg_dir / f"seg_{scene.scene_number:02d}.m4a"
        scene_tasks.append((scene, img_path, aud_path, cues, seg_dur, vid_dur, clip_path, padded_aud))

        render_infos.append(
            SceneRenderInfo(
                scene_number=scene.scene_number,
                chapter_title=scene.chapter_title,
                start_seconds=current_start,
                duration_seconds=seg_dur,
                clip_path=clip_path,
            )
        )
        padded_audio_paths.append(padded_aud)

        for rel_start, rel_end, text in cues:
            abs_start = current_start + rel_start
            abs_end = min(current_start + seg_dur - 0.05, current_start + rel_end)
            if abs_end <= abs_start:
                abs_end = abs_start + 1.5
            all_srt_entries.append(
                f"{srt_idx}\n"
                f"{format_srt_timestamp(abs_start)} --> {format_srt_timestamp(abs_end)}\n"
                f"{text.strip()}\n"
            )
            srt_idx += 1

        current_start += seg_dur

    def _render_one(task):
        scene, img_path, aud_path, _cues, seg_dur, vid_dur, clip_path, padded_aud = task
        print(f"      Animating Scene {scene.scene_number:02d}/{n_scenes} ({vid_dur:.1f}s, {config.video.provider})...")
        produce_scene_video_clip(
            scene=scene,
            image_path=img_path,
            output_clip=clip_path,
            video_duration=vid_dur,
            work_dir=work_dir,
            config=config,
            videos_dir=videos_dir,
            overwrite=overwrite,
        )
        if not padded_aud.exists() or overwrite:
            _pad_scene_audio(aud_path, padded_aud, seg_dur)

    workers = max(1, min(4, config.video.render_workers))
    if workers > 1 and len(scene_tasks) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_render_one, scene_tasks))
    else:
        for task in scene_tasks:
            _render_one(task)

    total_duration = current_start

    # 1. Cross-dissolve all animated video clips together
    stitched_video = work_dir / "stitched_video.mp4"
    _xfade_video_clips(render_infos, stitched_video, xfade_dur, config)

    # 2. Concatenate exact speech segments into voiceover_track.m4a
    aud_concat_txt = work_dir / "audio_concat.txt"
    aud_concat_txt.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in padded_audio_paths) + "\n",
        encoding="utf-8",
    )
    voice_track = work_dir / "voiceover_track.m4a"
    proc_aud = subprocess.run(
        [
            get_ffmpeg_exe(),
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(aud_concat_txt.resolve()),
            "-c",
            "copy",
            str(voice_track.resolve()),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc_aud.returncode != 0:
        raise RuntimeError(f"Audio concat failed:\n{proc_aud.stderr[-1200:]}")

    # 3. Export SRT & YouTube chapters
    srt_path = output_dir / "subtitles.srt"
    srt_path.write_text("\n".join(all_srt_entries), encoding="utf-8")
    (work_dir / "subtitles.srt").write_text("\n".join(all_srt_entries), encoding="utf-8")

    chapters_lines = [
        f"{format_youtube_timestamp(info.start_seconds)} {info.chapter_title}"
        for info in render_infos
    ]
    chapters_path = output_dir / "chapters.txt"
    chapters_path.write_text("\n".join(chapters_lines) + "\n", encoding="utf-8")

    # 4. Final master: video + burned subtitles + voiceover + ambient music bed
    final_mp4 = output_dir / f"{project.slug}.mp4"
    bed_path: Optional[Path] = None
    if config.audio_bed.enabled:
        bed_path = work_dir / "ambient_bed.wav"
        generate_ambient_bed(
            output_path=bed_path,
            duration_seconds=total_duration + 1.0,
            mood=config.audio_bed.mood,
            fade_seconds=config.audio_bed.fade_seconds,
        )

    final_cmd = [
        get_ffmpeg_exe(),
        "-y",
        "-i",
        str(stitched_video.resolve()),
        "-i",
        str(voice_track.resolve()),
    ]
    if bed_path is not None:
        final_cmd.extend(["-i", str(bed_path.resolve())])

    filter_parts: List[str] = []
    map_video = "0:v"
    if config.video.burn_subtitles and all_srt_entries:
        font_name = "Segoe UI" if platform.system() == "Windows" else "DejaVu Sans"
        style = (
            f"FontName={font_name},FontSize=20,Bold=1,"
            "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
            "BackColour=&H88000000,BorderStyle=4,Outline=1,Shadow=0,MarginV=34"
        )
        filter_parts.append(f"[0:v]subtitles=subtitles.srt:force_style='{style}'[vout]")
        map_video = "[vout]"

    if bed_path is not None:
        fade = config.audio_bed.fade_seconds
        fade_out_st = max(0.0, total_duration - fade)
        filter_parts.append(
            f"[2:a]aresample=44100,aformat=channel_layouts=stereo,"
            f"volume={config.audio_bed.volume:.3f},"
            f"afade=t=in:st=0:d={fade:.2f},"
            f"afade=t=out:st={fade_out_st:.2f}:d={fade:.2f}[bed];"
            f"[1:a][bed]amix=inputs=2:duration=first:dropout_transition=2,"
            f"alimiter=limit=0.95[aout]"
        )
        map_audio = "[aout]"
    else:
        map_audio = "1:a"

    if filter_parts:
        final_cmd.extend(["-filter_complex", ";".join(filter_parts)])

    final_cmd.extend(
        [
            "-map",
            map_video,
            "-map",
            map_audio,
            "-c:v",
            "libx264" if map_video == "[vout]" else "copy",
        ]
    )
    if map_video == "[vout]":
        final_cmd.extend(["-preset", config.video.preset, "-crf", str(config.video.crf)])
    final_cmd.extend(
        [
            "-c:a",
            "aac" if map_audio == "[aout]" else "copy",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(final_mp4.resolve()),
        ]
    )

    proc = subprocess.run(
        final_cmd,
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg final master failed:\n{proc.stderr[-1500:]}")

    return final_mp4, srt_path, chapters_path, render_infos


def _render_short_overlay_png(output_path: Path, channel_name: str, hook_headline: str = "") -> Path:
    """Create a sleek 720x1280 transparent HUD overlay for vertical YouTube Shorts."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 720, 1280
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    f_top = _load_ui_font(20, bold=True)
    f_hook = _load_ui_font(44, bold=True)
    f_cta = _load_ui_font(22, bold=True)

    # Top badge
    top_txt = channel_name.upper()[:28]
    tb = draw.textbbox((0, 0), top_txt, font=f_top)
    pw = (tb[2] - tb[0]) + 44
    px = (w - pw) // 2
    draw.rounded_rectangle([px, 64, px + pw, 108], radius=22, fill=(10, 14, 22, 195), outline=(224, 168, 68, 210), width=2)
    draw.text((px + 22, 74), top_txt, font=f_top, fill=(246, 200, 92, 255))

    # Immediate Frame-1 visual hook headline
    hook = " ".join((hook_headline or "").upper().split()[:4])
    if hook:
        hb = draw.textbbox((0, 0), hook, font=f_hook)
        hw = (hb[2] - hb[0]) + 44
        hx = (w - hw) // 2
        draw.rounded_rectangle([hx, 134, hx + hw, 204], radius=12, fill=(8, 12, 20, 195))
        draw.text((hx + 24, 148), hook, font=f_hook, fill=(0, 0, 0, 220))
        draw.text((hx + 22, 145), hook, font=f_hook, fill=(255, 252, 244, 255))

    # Bottom CTA pill above YouTube Shorts UI controls
    cta = "WATCH FULL DOCUMENTARY ON CHANNEL"
    cb = draw.textbbox((0, 0), cta, font=f_cta)
    cw = (cb[2] - cb[0]) + 48
    cx = (w - cw) // 2
    draw.rounded_rectangle([cx, 1055, cx + cw, 1105], radius=12, fill=(212, 148, 48, 235))
    draw.text((cx + 24, 1067), cta, font=f_cta, fill=(14, 16, 22, 255))

    img.save(output_path, format="PNG")
    return output_path


def build_shorts_teaser(
    project: StoryProject,
    render_infos: List[SceneRenderInfo],
    scene_assets: List[Tuple[Path, Path, float, List[Tuple[float, float, str]]]],
    work_dir: Path,
    output_dir: Path,
    config: ChannelConfig,
) -> Path:
    """Build a vertical 9:16 YouTube Short (25-52s) from the opening hook scenes."""
    aud_seg_dir = work_dir / "audio_segments"
    use_count = 1
    if len(render_infos) >= 2 and (render_infos[0].duration_seconds + render_infos[1].duration_seconds) <= 52.0:
        use_count = 2

    chosen_infos = render_infos[:use_count]
    short_dur = sum(r.duration_seconds for r in chosen_infos)

    # Build Short SRT directly from the chosen opening scenes
    short_srt_entries: List[str] = []
    idx = 1
    cursor = 0.0
    for info, (_img, _aud, _dur, cues) in zip(chosen_infos, scene_assets[:use_count]):
        for rel_s, rel_e, txt in cues:
            abs_s = cursor + rel_s
            abs_e = min(cursor + info.duration_seconds - 0.05, cursor + rel_e)
            if abs_e <= abs_s:
                abs_e = abs_s + 1.4
            short_srt_entries.append(
                f"{idx}\n{format_srt_timestamp(abs_s)} --> {format_srt_timestamp(abs_e)}\n{txt.strip()}\n"
            )
            idx += 1
        cursor += info.duration_seconds

    short_srt = work_dir / "short_subtitles.srt"
    short_srt.write_text("\n".join(short_srt_entries), encoding="utf-8")

    # Fast-cut visual montage across up to 6 animated scenes (5-7s per cut) for high Shorts retention
    n_cuts = max(1, min(6, len(render_infos)))
    cut_dur = short_dur / n_cuts
    vid_lines: List[str] = []
    for r in render_infos[:n_cuts]:
        start_t = min(4.6, max(0.0, r.duration_seconds - cut_dur - 0.2))
        end_t = min(r.duration_seconds, start_t + cut_dur)
        vid_lines.append(f"file '{r.clip_path.resolve().as_posix()}'")
        vid_lines.append(f"inpoint {start_t:.3f}")
        vid_lines.append(f"outpoint {end_t:.3f}")

    vid_list = work_dir / "short_vid_concat.txt"
    vid_list.write_text("\n".join(vid_lines) + "\n", encoding="utf-8")
    aud_list = work_dir / "short_aud_concat.txt"
    aud_list.write_text(
        "\n".join(
            f"file '{(aud_seg_dir / f'seg_{r.scene_number:02d}.m4a').resolve().as_posix()}'"
            for r in chosen_infos
        )
        + "\n",
        encoding="utf-8",
    )

    hook_txt = project.thumbnail_text or project.scenes[0].chapter_title
    hud_png = _render_short_overlay_png(work_dir / "fx_assets" / "short_hud.png", config.channel_name, hook_txt)
    bed_wav = work_dir / "ambient_bed.wav"
    short_mp4 = output_dir / f"{project.slug}_short.mp4"

    font_name = "Segoe UI" if platform.system() == "Windows" else "DejaVu Sans"
    sub_style = (
        f"FontName={font_name},FontSize=13,Bold=1,Alignment=2,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BackColour=&H99000000,BorderStyle=4,Outline=1,Shadow=0,MarginV=92"
    )

    cmd = [
        get_ffmpeg_exe(),
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(vid_list.resolve()),
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(aud_list.resolve()),
        "-loop",
        "1",
        "-t",
        f"{short_dur:.3f}",
        "-i",
        str(hud_png.resolve()),
    ]
    if bed_wav.exists():
        cmd.extend(["-i", str(bed_wav.resolve())])

    vf = (
        f"[0:v]scale=-1:1280:flags=lanczos,crop=720:1280,"
        f"subtitles=short_subtitles.srt:force_style='{sub_style}'[vsub];"
        f"[2:v]fps={config.video.fps},format=rgba[hud];"
        f"[vsub][hud]overlay=0:0:shortest=1,format=yuv420p[vout]"
    )
    if bed_wav.exists():
        af = (
            f"[3:a]aresample=44100,aformat=channel_layouts=stereo,"
            f"volume={config.audio_bed.volume * 1.15:.3f},atrim=0:{short_dur:.3f}[bed];"
            f"[1:a][bed]amix=inputs=2:duration=first:dropout_transition=1,alimiter=limit=0.95[aout]"
        )
        fc = f"{vf};{af}"
        map_a = "[aout]"
    else:
        fc = vf
        map_a = "1:a"

    cmd.extend(
        [
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            map_a,
            "-t",
            f"{short_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            config.video.preset,
            "-crf",
            str(config.video.crf),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(short_mp4.resolve()),
        ]
    )
    proc = subprocess.run(cmd, cwd=str(work_dir), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg Shorts render failed:\n{proc.stderr[-1200:]}")
    return short_mp4
