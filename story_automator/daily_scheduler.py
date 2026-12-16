"""Daily 5-video midnight batch runner, topic queue auto-refill, and staggered YouTube uploader."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from .pipeline import load_config, run_story_pipeline
from .schemas import ChannelConfig
from .script_generator import slugify
from .seo_optimizer import optimize_and_score_metadata, research_topic_seo
from .youtube_uploader import upload_video_package


class ChannelProfile(BaseModel):
    profile_name: str = "dharmesh-qtonz-dev"
    google_account_email: str = "dharmesh.qtonz.dev@gmail.com"
    channel_name: str = "Archive of the Unexplained"
    handle: str = "@ArchiveOfTheUnexplained"
    category_id: str = "27"
    default_language: str = "en"
    made_for_kids: bool = False
    videos_per_day: int = 1
    upload_shorts: bool = True
    run_time_local: str = "00:00"
    privacy_status: str = "private"
    use_scheduled_publish: bool = True
    stagger_publish_hours: List[int] = Field(default_factory=lambda: [18])
    short_stagger_publish_hours: List[int] = Field(default_factory=lambda: [12])
    upload_captions: bool = False
    auto_playlist: bool = True
    auto_refill_queue: bool = True
    min_queue_buffer: int = 10
    refill_batch_size: int = 20
    default_tags: List[str] = Field(default_factory=list)
    description_footer: str = ""


class QueueTopic(BaseModel):
    topic: str
    slug: Optional[str] = None
    target_minutes: float = 6.0
    tone: Optional[str] = None
    mood: Optional[str] = None
    story_file: Optional[str] = None
    images_dir: Optional[str] = None
    videos_dir: Optional[str] = None


class RefillBatch(BaseModel):
    topics: List[QueueTopic]


def _refill_topic_queue_with_gemini(
    existing_topics: List[QueueTopic],
    profile: ChannelProfile,
    count: int,
) -> List[QueueTopic]:
    """Generate fresh non-duplicate 5-10 min documentary story topics using Gemini."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return []

    from google import genai
    from google.genai import types

    existing_titles = "\n".join(f"- {t.topic}" for t in existing_topics[-40:])
    prompt = f"""
Generate {count} brand-new, high-retention 5-to-10 minute YouTube storytelling documentary topics
for the channel "{profile.channel_name}".

Rotate evenly across these 5 content pillars:
1. Maritime & Ghost Ship Mysteries (mood: "mystery")
2. Forgotten Historical Disappearances (mood: "history")
3. Ancient Wonders & Lost Civilizations (mood: "history")
4. Strange Science & Nature Enigmas (mood: "scifi")
5. True Survival & Expedition Epics (mood: "calm")

Rules:
- Favor specific, overlooked, low-competition true incidents (exact years, forgotten shipwrecks, declassified events, unusual medical/scientific anomalies) that curious viewers actively search for, rather than over-saturated mega-topics covered by 10M-sub channels.
- Frame each `topic` with high curiosity and search intent (e.g., "The 1948 Taman Shud Case: The Unbreakable Cipher Found in a Dead Man's Pocket").
- Each `target_minutes` must be between 5.5 and 8.0.
- Give each a unique URL-safe `slug`.
- Do NOT repeat or overlap with any of these existing topics:
{existing_titles}
""".strip()

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=60_000))
    for model_name in ("gemini-3.5-flash-lite", "gemini-4-hydrogen"):
        try:
            inter = client.interactions.create(
                model=model_name,
                input=prompt,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": RefillBatch.model_json_schema(),
                },
                store=False,
            )
            batch = RefillBatch.model_validate_json(inter.output_text)
            return batch.topics
        except Exception as exc:
            print(f"Queue refill via {model_name} skipped: {exc}")
    return []


def compute_staggered_publish_iso(slot_index: int, stagger_hours: List[int]) -> str:
    """Compute a future UTC ISO-8601 publishAt timestamp for slot_index based on local hours."""
    local_now = datetime.now().astimezone()
    hour = stagger_hours[slot_index % len(stagger_hours)] if stagger_hours else (6 + slot_index * 4)
    target_local = local_now.replace(hour=hour % 24, minute=0, second=0, microsecond=0)
    # Must be comfortably in the future for YouTube publishAt
    if target_local <= local_now + timedelta(minutes=20):
        target_local = target_local + timedelta(days=1)
    return target_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_daily_batch(
    profile_path: Path,
    queue_path: Path,
    history_path: Path,
    config_path: Optional[Path],
    output_root: Path,
    credentials_root: Path,
    count_override: Optional[int] = None,
    dry_run: bool = False,
    upload_enabled: bool = True,
) -> List[Dict[str, Any]]:
    """Build and upload up to `videos_per_day` (5) videos for the channel's midnight run."""
    profile = ChannelProfile.model_validate_json(profile_path.read_text(encoding="utf-8"))
    base_config: ChannelConfig = load_config(config_path)

    raw_queue = json.loads(queue_path.read_text(encoding="utf-8"))
    queue: List[QueueTopic] = [QueueTopic.model_validate(item) for item in raw_queue]

    if history_path.exists():
        history: List[Dict[str, Any]] = json.loads(history_path.read_text(encoding="utf-8"))
    else:
        history = []

    done_slugs = {entry.get("slug") for entry in history if entry.get("slug")}

    def _slug_for(item: QueueTopic) -> str:
        return item.slug or slugify(item.topic)

    pending = [item for item in queue if _slug_for(item) not in done_slugs]

    if (
        profile.auto_refill_queue
        and len(pending) < profile.min_queue_buffer
        and os.environ.get("GEMINI_API_KEY")
    ):
        print(f"Queue low ({len(pending)} pending); generating {profile.refill_batch_size} new topics...")
        new_items = _refill_topic_queue_with_gemini(queue, profile, profile.refill_batch_size)
        existing_slugs = {_slug_for(q) for q in queue}
        added = 0
        for ni in new_items:
            s = _slug_for(ni)
            if s not in existing_slugs:
                ni.slug = s
                queue.append(ni)
                existing_slugs.add(s)
                added += 1
        if added:
            queue_path.write_text(
                json.dumps([q.model_dump(exclude_none=True) for q in queue], indent=2),
                encoding="utf-8",
            )
            pending = [item for item in queue if _slug_for(item) not in done_slugs]
            print(f"Added {added} fresh topics to {queue_path}.")

    limit = count_override if count_override is not None else profile.videos_per_day
    todays_batch = pending[:limit]
    if not todays_batch:
        print("No pending topics left in queue.")
        return []

    print(f"Starting daily batch for '{profile.channel_name}' ({len(todays_batch)} videos, dry_run={dry_run})...")
    results: List[Dict[str, Any]] = []

    for idx, item in enumerate(todays_batch):
        slug = _slug_for(item)
        cfg = base_config.model_copy(deep=True)
        cfg.channel_name = profile.channel_name
        if item.mood in ("mystery", "history", "calm", "scifi"):
            cfg.audio_bed.mood = item.mood  # type: ignore[assignment]

        publish_at_iso = (
            compute_staggered_publish_iso(idx, profile.stagger_publish_hours)
            if profile.use_scheduled_publish
            else None
        )
        print(f"\n=== Daily Slot {idx + 1}/{len(todays_batch)}: {item.topic} (publish_at={publish_at_iso or 'immediate'}) ===")

        if dry_run:
            results.append(
                {
                    "slot": idx + 1,
                    "slug": slug,
                    "topic": item.topic,
                    "target_minutes": item.target_minutes,
                    "mood": cfg.audio_bed.mood,
                    "publish_at": publish_at_iso,
                    "status": "DRY_RUN",
                }
            )
            continue

        metadata = run_story_pipeline(
            config=cfg,
            output_root=output_root,
            topic=None if item.story_file else item.topic,
            story_file=Path(item.story_file) if item.story_file else None,
            images_dir=Path(item.images_dir) if item.images_dir else None,
            videos_dir=Path(item.videos_dir) if item.videos_dir else None,
            target_minutes=item.target_minutes,
            tone=item.tone,
            slug=slug,
        )

        # Merge channel default tags
        merged_tags = list(dict.fromkeys(list(metadata.get("tags", [])) + profile.default_tags))
        metadata["tags"] = merged_tags

        upload_info: Dict[str, Any] = {"status": "RENDERED_ONLY"}
        short_upload_info: Dict[str, Any] = {}
        if upload_enabled:
            upload_info = upload_video_package(
                profile_name=profile.profile_name,
                metadata=metadata,
                credentials_root=credentials_root,
                privacy_status=profile.privacy_status,
                publish_at_iso=publish_at_iso,
                category_id=profile.category_id,
                default_language=profile.default_language,
                made_for_kids=profile.made_for_kids,
                upload_captions=profile.upload_captions,
                auto_playlist=profile.auto_playlist,
                description_footer=profile.description_footer,
            )

            short_file = metadata.get("short_video_file")
            if profile.upload_shorts and short_file and Path(short_file).exists():
                short_publish_iso = (
                    compute_staggered_publish_iso(idx, profile.short_stagger_publish_hours)
                    if profile.use_scheduled_publish
                    else None
                )
                raw_short_title = (metadata.get("short_title") or metadata["title"]).strip()
                short_base = raw_short_title.replace("#Shorts", "").strip().rstrip(" -:|")
                short_research = research_topic_seo(metadata["title"])
                kw_tokens = [tok for tok in short_research.primary_keyword.lower().split() if len(tok) > 2]
                if kw_tokens and not all(tok in short_base.lower() for tok in kw_tokens[:2]):
                    subject_prefix = short_research.primary_keyword.title()
                    short_base = f"{subject_prefix}: {short_base}"
                if len(short_base) < 35:
                    short_base = f"{short_base} Mystery Explained"
                short_base = short_base[:56].rstrip(" -:|")
                kw_line = ", ".join(short_research.autocomplete_keywords[:4]) or metadata["title"]
                raw_short_desc = (
                    f"{metadata['title']} — watch the full {metadata['duration_formatted']} documentary now on {profile.channel_name}!\n\n"
                    f"Dive deeper into the real historical evidence, timeline, eyewitness reports, and competing theories behind {kw_line}. "
                    f"Subscribe for new unexplained true mysteries and survival documentaries every day."
                )
                s_title, s_desc, s_tags, s_score, _ = optimize_and_score_metadata(
                    title=short_base,
                    description=raw_short_desc,
                    tags=list(dict.fromkeys(["Shorts", *metadata.get("tags", [])])),
                    research=short_research,
                )
                short_meta = {
                    "title": f"{s_title[:58].rstrip()} #Shorts",
                    "description": f"{s_desc}\n#Shorts",
                    "tags": list(dict.fromkeys(["Shorts", *s_tags]))[:20],
                    "video_file": short_file,
                    "subtitles_file": metadata.get("short_subtitles_file"),
                    "mood": metadata.get("mood"),
                }
                print(f"      Uploading paired 9:16 Short (SEO={s_score}/100, publish_at={short_publish_iso or 'immediate'})...")
                short_res = upload_video_package(
                    profile_name=profile.profile_name,
                    metadata=short_meta,
                    credentials_root=credentials_root,
                    privacy_status=profile.privacy_status,
                    publish_at_iso=short_publish_iso,
                    category_id=profile.category_id,
                    default_language=profile.default_language,
                    made_for_kids=profile.made_for_kids,
                    upload_captions=profile.upload_captions,
                    auto_playlist=False,
                )
                short_upload_info = {
                    "short_video_id": short_res.get("video_id"),
                    "short_watch_url": short_res.get("watch_url"),
                    "short_publish_at": short_res.get("publish_at"),
                }

        record = {
            "slot": idx + 1,
            "slug": slug,
            "topic": item.topic,
            "title": metadata["title"],
            "duration": metadata["duration_formatted"],
            "processed_at": datetime.now().astimezone().isoformat(),
            **upload_info,
            **short_upload_info,
        }
        history.append(record)
        history_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
        results.append(record)

    return results
