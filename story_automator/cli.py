"""Command-line interface for YouTube Story Automator."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import List

import edge_tts

from .daily_scheduler import run_daily_batch
from .pipeline import load_config, run_story_pipeline
from .schemas import StoryProject, StoryScene, TopicItem
from .sunday_seo_refresh import run_sunday_seo_refresh
from .youtube_uploader import (
    authenticate_profile,
    get_authenticated_channel_info,
    upload_video_package,
)


def _cmd_run(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config) if args.config else None)
    if args.voice:
        config.voice.edge_voice = args.voice
    if args.voice_provider:
        config.voice.provider = args.voice_provider
    if args.image_provider:
        config.images.provider = args.image_provider
    if args.video_provider:
        config.video.provider = args.video_provider
    if args.no_subtitles:
        config.video.burn_subtitles = False
    if args.no_chapter_cards:
        config.video.chapter_cards = False
    if args.no_music:
        config.audio_bed.enabled = False
    if args.width and args.height:
        config.video.width = args.width
        config.video.height = args.height
    if args.fps:
        config.video.fps = args.fps

    run_story_pipeline(
        config=config,
        output_root=Path(args.out),
        topic=args.topic,
        story_file=Path(args.story_file) if args.story_file else None,
        images_dir=Path(args.images_dir) if args.images_dir else None,
        videos_dir=Path(args.videos_dir) if args.videos_dir else None,
        target_minutes=args.minutes,
        tone=args.tone,
        slug=args.slug,
        overwrite=args.overwrite,
    )
    return 0


def _cmd_batch(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config) if args.config else None)
    raw = json.loads(Path(args.topics_file).read_text(encoding="utf-8"))
    items: List[TopicItem] = [TopicItem.model_validate(x) for x in raw]
    out_root = Path(args.out)

    for idx, item in enumerate(items, start=1):
        print(f"\n=== Batch item {idx}/{len(items)}: {item.topic} ===")
        slug = item.slug or item.topic.lower().replace(" ", "-")[:48]
        done_marker = out_root / slug / "youtube_metadata.json"
        if done_marker.exists() and not args.overwrite:
            print(f"Skipping '{slug}' (already built; pass --overwrite to rebuild).")
            continue

        run_story_pipeline(
            config=config,
            output_root=out_root,
            topic=item.topic,
            story_file=Path(item.story_file) if item.story_file else None,
            images_dir=Path(item.images_dir) if item.images_dir else None,
            videos_dir=Path(item.videos_dir) if item.videos_dir else None,
            target_minutes=item.target_minutes,
            tone=item.tone,
            slug=item.slug,
            overwrite=args.overwrite,
        )
    return 0


def _cmd_init_story(args: argparse.Namespace) -> int:
    sample = StoryProject(
        slug="sample-story",
        title="Sample 5-Minute Story Title",
        hook="Open with an unforgettable question or mysterious detail.",
        description="Write a compelling YouTube video description here.",
        tags=["storytelling", "documentary", "mystery", "history"],
        thumbnail_prompt="Dramatic atmospheric wide shot representing the story climax",
        target_minutes=5.5,
        scenes=[
            StoryScene(
                scene_number=1,
                chapter_title="The Cold Open",
                narration="Write 60 to 80 spoken words for scene one.",
                image_prompt="Wide cinematic painting of the opening setting at twilight",
                camera_motion="zoom_in",
            ),
            StoryScene(
                scene_number=2,
                chapter_title="The Turning Point",
                narration="Write 60 to 80 spoken words for scene two.",
                image_prompt="Close atmospheric illustration of the central clue",
                camera_motion="pan_right",
            ),
        ],
    )
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(sample.model_dump_json(indent=2), encoding="utf-8")
    print(f"Template written to {dest}")
    return 0


def _cmd_list_voices(args: argparse.Namespace) -> int:
    voices = asyncio.run(edge_tts.list_voices())
    filt = (args.lang or "en-").lower()
    for v in voices:
        if filt in v["Locale"].lower() or filt in v["ShortName"].lower():
            print(f"{v['ShortName']:36s} | {v['Gender']:6s} | {v['Locale']}")
    return 0


def _cmd_youtube_auth(args: argparse.Namespace) -> int:
    info = authenticate_profile(
        profile_name=args.profile,
        credentials_root=Path(args.credentials_dir),
        open_browser=not args.no_browser,
        login_hint=args.login_hint,
    )
    print("Linked YouTube channel:")
    print(json.dumps(info, indent=2))
    return 0


def _cmd_youtube_whoami(args: argparse.Namespace) -> int:
    info = get_authenticated_channel_info(
        profile_name=args.profile,
        credentials_root=Path(args.credentials_dir),
    )
    print(json.dumps(info, indent=2))
    return 0


def _cmd_upload(args: argparse.Namespace) -> int:
    meta = json.loads(Path(args.metadata).read_text(encoding="utf-8"))
    res = upload_video_package(
        profile_name=args.profile,
        metadata=meta,
        credentials_root=Path(args.credentials_dir),
        privacy_status=args.privacy,
        publish_at_iso=args.publish_at,
    )
    print(json.dumps(res, indent=2))
    return 0


def _cmd_daily_run(args: argparse.Namespace) -> int:
    results = run_daily_batch(
        profile_path=Path(args.profile_file),
        queue_path=Path(args.queue_file),
        history_path=Path(args.history_file),
        config_path=Path(args.config) if args.config else None,
        output_root=Path(args.out),
        credentials_root=Path(args.credentials_dir),
        count_override=args.count,
        dry_run=args.dry_run,
        upload_enabled=not args.no_upload,
    )
    print(json.dumps(results, indent=2))
    return 0


def _cmd_sunday_refresh(args: argparse.Namespace) -> int:
    results = run_sunday_seo_refresh(
        profile_path=Path(args.profile_file),
        refresh_history_path=Path(args.refresh_history_file),
        credentials_root=Path(args.credentials_dir),
        max_videos=args.max_videos,
        max_views_threshold=args.max_views,
        min_age_hours=args.min_age_hours,
        cooldown_days=args.cooldown_days,
        refresh_thumbnails=not args.no_thumbnails,
        dry_run=args.dry_run,
    )
    print(json.dumps(results, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="story_automator",
        description="Automated 5-10 minute YouTube story video builder (script + images + voiceover + MP4).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Generate one complete YouTube story video.")
    p_run.add_argument("--topic", help="Story topic (uses Gemini 4 when GEMINI_API_KEY is set).")
    p_run.add_argument("--story-file", help="Path to a pre-written story.json file.")
    p_run.add_argument("--images-dir", help="Optional folder containing scene_01.png, scene_02.png, ...")
    p_run.add_argument("--videos-dir", help="Optional folder containing pre-generated scene_01.mp4, scene_02.mp4, ...")
    p_run.add_argument("--config", default="config.example.json", help="Path to channel config JSON.")
    p_run.add_argument("--out", default="output", help="Output root directory.")
    p_run.add_argument("--minutes", type=float, help="Target duration (5.0 to 10.0 minutes).")
    p_run.add_argument("--tone", help="Override narrative tone.")
    p_run.add_argument("--slug", help="Override output folder slug.")
    p_run.add_argument("--voice", help="Override Edge TTS voice name (e.g. en-US-BrianNeural).")
    p_run.add_argument("--voice-provider", choices=["edge-tts", "gemini"], help="Voice synthesis backend.")
    p_run.add_argument("--image-provider", choices=["wikimedia", "gemini", "directory", "fallback"], help="Image backend.")
    p_run.add_argument(
        "--video-provider",
        choices=["motion-fx", "gemini-omni", "directory", "ken-burns"],
        help="Scene video animation backend (default: motion-fx; gemini-omni uses Gemini Omni 1.2 Flash).",
    )
    p_run.add_argument("--width", type=int, help="Video width (e.g. 1920 or 1280).")
    p_run.add_argument("--height", type=int, help="Video height (e.g. 1080 or 720).")
    p_run.add_argument("--fps", type=int, help="Video frames per second (e.g. 24 or 30).")
    p_run.add_argument("--no-subtitles", action="store_true", help="Disable burned-in subtitles (still writes .srt).")
    p_run.add_argument("--no-chapter-cards", action="store_true", help="Disable animated chapter lower-third cards.")
    p_run.add_argument("--no-music", action="store_true", help="Disable ambient background music bed.")
    p_run.add_argument("--overwrite", action="store_true", help="Regenerate cached audio/images.")
    p_run.set_defaults(func=_cmd_run)

    p_batch = sub.add_parser("batch", help="Process a JSON queue of topics into YouTube videos.")
    p_batch.add_argument("--topics-file", required=True, help="JSON array of TopicItem objects.")
    p_batch.add_argument("--config", default="config.example.json", help="Path to channel config JSON.")
    p_batch.add_argument("--out", default="output", help="Output root directory.")
    p_batch.add_argument("--overwrite", action="store_true", help="Rebuild already completed slugs.")
    p_batch.set_defaults(func=_cmd_batch)

    p_init = sub.add_parser("init-story", help="Create a starter story.json template.")
    p_init.add_argument("--out", default="stories/template_story.json", help="Destination path.")
    p_init.set_defaults(func=_cmd_init_story)

    p_voices = sub.add_parser("list-voices", help="List available Edge TTS neural voices.")
    p_voices.add_argument("--lang", default="en-", help="Language/locale filter (default: en-).")
    p_voices.set_defaults(func=_cmd_list_voices)

    p_auth = sub.add_parser("youtube-auth", help="Authenticate a specific Gmail/YouTube channel profile.")
    p_auth.add_argument("--profile", default="dharmesh-qtonz-dev", help="Isolated credential profile name.")
    p_auth.add_argument("--credentials-dir", default="credentials", help="Credentials root directory.")
    p_auth.add_argument(
        "--login-hint",
        default="dharmesh.qtonz.dev@gmail.com",
        help="Google account email hint pre-selected during OAuth sign-in.",
    )
    p_auth.add_argument(
        "--no-browser",
        action="store_true",
        help="Print URL instead of opening default browser (best for signing into a different Gmail in Incognito).",
    )
    p_auth.set_defaults(func=_cmd_youtube_auth)

    p_who = sub.add_parser("youtube-whoami", help="Verify which YouTube channel is linked to a profile.")
    p_who.add_argument("--profile", default="dharmesh-qtonz-dev", help="Isolated credential profile name.")
    p_who.add_argument("--credentials-dir", default="credentials", help="Credentials root directory.")
    p_who.set_defaults(func=_cmd_youtube_whoami)

    p_up = sub.add_parser("upload", help="Upload a rendered video package (youtube_metadata.json) to YouTube.")
    p_up.add_argument("--metadata", required=True, help="Path to output/<slug>/youtube_metadata.json.")
    p_up.add_argument("--profile", default="dharmesh-qtonz-dev", help="Isolated credential profile name.")
    p_up.add_argument("--credentials-dir", default="credentials", help="Credentials root directory.")
    p_up.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    p_up.add_argument("--publish-at", help="Optional UTC ISO-8601 schedule time (e.g. 2026-12-05T06:00:00Z).")
    p_up.set_defaults(func=_cmd_upload)

    p_daily = sub.add_parser("daily-run", help="Run daily 5-video generation & upload batch.")
    p_daily.add_argument("--profile-file", default="channel/channel_profile.json")
    p_daily.add_argument("--queue-file", default="channel/topics_queue.json")
    p_daily.add_argument("--history-file", default="channel/published_history.json")
    p_daily.add_argument("--config", default="config.example.json")
    p_daily.add_argument("--out", default="output")
    p_daily.add_argument("--credentials-dir", default="credentials")
    p_daily.add_argument("--count", type=int, help="Override number of videos to process.")
    p_daily.add_argument("--no-upload", action="store_true", help="Render videos only without uploading.")
    p_daily.add_argument("--dry-run", action="store_true", help="Preview the 5 scheduled slots without rendering.")
    p_daily.set_defaults(func=_cmd_daily_run)

    p_sun = sub.add_parser(
        "sunday-refresh",
        help="Refresh title, description, tags, and thumbnail SEO on existing low-view videos (no new uploads).",
    )
    p_sun.add_argument("--profile-file", default="channel/channel_profile.json")
    p_sun.add_argument("--refresh-history-file", default="channel/seo_refresh_history.json")
    p_sun.add_argument("--credentials-dir", default="credentials")
    p_sun.add_argument("--max-videos", type=int, default=5, help="Max existing videos to optimize per run.")
    p_sun.add_argument("--max-views", type=int, default=100, help="Only refresh videos at or below this view count.")
    p_sun.add_argument("--min-age-hours", type=int, default=48, help="Skip videos newer than this many hours.")
    p_sun.add_argument("--cooldown-days", type=int, default=14, help="Skip videos already refreshed within this window.")
    p_sun.add_argument("--no-thumbnails", action="store_true", help="Only update title/description/tags SEO.")
    p_sun.add_argument("--dry-run", action="store_true", help="Preview eligible low-view videos without updating.")
    p_sun.set_defaults(func=_cmd_sunday_refresh)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)
