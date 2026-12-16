"""End-to-end orchestration for building a 5-10 minute YouTube story video."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .image_provider import create_youtube_thumbnail, resolve_scene_images
from .schemas import ChannelConfig, StoryProject
from .script_generator import generate_story_with_gemini, load_story_file, slugify
from .seo_optimizer import optimize_and_score_metadata, research_topic_seo
from .video_composer import build_shorts_teaser, compose_full_video
from .voice_provider import synthesize_scene_audio, synthesize_text_audio


def load_config(config_path: Optional[Path]) -> ChannelConfig:
    if config_path and config_path.exists():
        return ChannelConfig.model_validate_json(config_path.read_text(encoding="utf-8"))
    return ChannelConfig()


def run_story_pipeline(
    config: ChannelConfig,
    output_root: Path,
    topic: Optional[str] = None,
    story_file: Optional[Path] = None,
    images_dir: Optional[Path] = None,
    videos_dir: Optional[Path] = None,
    target_minutes: Optional[float] = None,
    tone: Optional[str] = None,
    slug: Optional[str] = None,
    overwrite: bool = False,
) -> dict:
    """Execute the full story-to-video pipeline and return artifact paths."""
    if story_file is not None:
        print(f"[1/5] Loading story script from {story_file}...")
        project = load_story_file(story_file)
    elif topic:
        print(f"[1/5] Generating {target_minutes or config.target_duration_minutes:.1f}-minute story script via Gemini...")
        project = generate_story_with_gemini(
            topic=topic,
            config=config,
            target_minutes=target_minutes,
            tone=tone,
            slug=slug,
        )
    else:
        raise ValueError("Provide either --topic (with GEMINI_API_KEY) or --story-file.")

    project_slug = slug or project.slug or slugify(project.title)
    project.slug = project_slug

    project_dir = output_root / project_slug
    work_dir = project_dir / "_work"
    project_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Save resolved story.json alongside output for reproducibility
    (project_dir / "story.json").write_text(
        project.model_dump_json(indent=2),
        encoding="utf-8",
    )

    print(f"[2/5] Preparing {len(project.scenes)} scene visuals...")
    image_paths = resolve_scene_images(
        project=project,
        work_dir=work_dir,
        config=config,
        images_dir=images_dir,
        overwrite=overwrite,
    )

    print(f"[3/5] Synthesizing voiceover ({config.voice.provider})...")
    scene_assets = []
    total_speech_seconds = 0.0
    for scene, img_path in zip(project.scenes, image_paths):
        aud_path, dur_s, cues = synthesize_scene_audio(
            scene=scene,
            work_dir=work_dir,
            config=config,
            overwrite=overwrite,
        )
        total_speech_seconds += dur_s
        print(f"      Scene {scene.scene_number:02d}/{len(project.scenes)}: {dur_s:.1f}s - {scene.chapter_title}")
        scene_assets.append((img_path, aud_path, dur_s, cues))

    print(f"[4/5] Rendering animated scenes ({config.video.provider}), transitions, subtitles, and audio mix (~{total_speech_seconds / 60:.1f} min)...")
    final_mp4, srt_path, chapters_path, render_infos = compose_full_video(
        project=project,
        scene_assets=scene_assets,
        work_dir=work_dir,
        output_dir=project_dir,
        config=config,
        videos_dir=videos_dir,
        overwrite=overwrite,
    )

    print("[5/5] Generating YouTube thumbnail and upload metadata...")
    custom_thumb = (images_dir / "thumbnail.png") if images_dir else None
    thumb_path = create_youtube_thumbnail(
        project=project,
        hero_image_path=image_paths[0],
        output_path=project_dir / "thumbnail.png",
        custom_thumbnail=custom_thumb,
        mood=config.audio_bed.mood,
    )

    short_mp4: Optional[Path] = None
    if config.video.generate_short:
        print("      Building 9:16 YouTube Short teaser...")
        short_voice_asset = None
        short_script = (project.short_hook_narration or "").strip()
        if short_script:
            short_voice_asset = synthesize_text_audio(
                text=short_script,
                out_path=work_dir / "audio" / "short_hook.mp3",
                config=config,
                rate_override="+6%",
                max_words=3,
                overwrite=overwrite,
            )
        short_mp4 = build_shorts_teaser(
            project=project,
            render_infos=render_infos,
            scene_assets=scene_assets,
            work_dir=work_dir,
            output_dir=project_dir,
            config=config,
            short_voice_asset=short_voice_asset,
        )

    chapters_text = chapters_path.read_text(encoding="utf-8").strip()
    raw_description = f"{project.description.strip()}\n\nChapters:\n{chapters_text}\n"
    research = research_topic_seo(project.title)
    opt_title, opt_desc, opt_tags, seo_score, seo_notes = optimize_and_score_metadata(
        title=project.title,
        description=raw_description,
        tags=project.tags,
        research=research,
        engagement_question=project.engagement_question or "",
    )
    print(f"      vidIQ-style SEO Score: {seo_score}/100" + (f" (notes: {', '.join(seo_notes)})" if seo_notes else ""))
    total_video_seconds = sum(r.duration_seconds for r in render_infos)

    metadata = {
        "title": opt_title,
        "short_title": project.short_title,
        "slug": project.slug,
        "mood": config.audio_bed.mood,
        "seo_score": seo_score,
        "seo_keywords": research.autocomplete_keywords[:10],
        "duration_seconds": round(total_video_seconds, 2),
        "duration_formatted": f"{int(total_video_seconds // 60):02d}:{int(total_video_seconds % 60):02d}",
        "scene_count": len(render_infos),
        "description": opt_desc,
        "tags": opt_tags,
        "video_file": str(final_mp4.resolve()),
        "short_video_file": str(short_mp4.resolve()) if short_mp4 else None,
        "short_subtitles_file": str((work_dir / "short_subtitles.srt").resolve()) if short_mp4 else None,
        "thumbnail_file": str(thumb_path.resolve()),
        "subtitles_file": str(srt_path.resolve()),
        "chapters_file": str(chapters_path.resolve()),
    }
    meta_path = project_dir / "youtube_metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    print(f"\nDone! Video ready: {final_mp4} ({metadata['duration_formatted']})")
    return metadata
