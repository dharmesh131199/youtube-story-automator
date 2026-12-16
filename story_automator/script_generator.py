"""Story script generation via Gemini Interactions API or local JSON file."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from .schemas import ChannelConfig, StoryProject
from .seo_optimizer import research_topic_seo


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug[:64] or "untitled-story"


def load_story_file(path: Path) -> StoryProject:
    data = json.loads(path.read_text(encoding="utf-8"))
    return StoryProject.model_validate(data)


def generate_story_with_gemini(
    topic: str,
    config: ChannelConfig,
    target_minutes: Optional[float] = None,
    tone: Optional[str] = None,
    slug: Optional[str] = None,
) -> StoryProject:
    """Generate a full 5-10 minute structured YouTube story using Gemini 4."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Set GEMINI_API_KEY or pass --story-file to use an existing story JSON."
        )

    from google import genai

    minutes = target_minutes or config.target_duration_minutes
    minutes = max(5.0, min(9.5, minutes))
    target_words = int(minutes * 140)
    scene_count = max(10, min(16, int(round(minutes * 2.0))))
    words_per_scene = max(48, min(68, target_words // scene_count))
    story_tone = tone or config.script.tone
    story_slug = slug or slugify(topic)
    research = research_topic_seo(topic)
    kw_block = ", ".join(research.autocomplete_keywords[:8]) or topic
    comp_block = "\n".join(f"   - {t}" for t in research.competitor_titles) or "   - (none sampled)"

    prompt = f"""
You are an elite documentary & narrative YouTube scriptwriter for the channel "{config.channel_name}".
Write a gripping, immersive, completely original {minutes:.1f}-minute narrative story script about:
TOPIC: {topic}

Real YouTube Search Autocomplete keywords viewers type:
{kw_block}

Top existing YouTube titles for benchmark inspiration (make yours sharper & more clickable):
{comp_block}

Target audience: {config.script.audience}
Narrative tone: {story_tone}

Strict requirements:
1. Total spoken word count across all scenes MUST stay between {int(target_words * 0.9)} and {int(target_words * 1.05)} words (~{minutes:.1f} minutes). Do NOT exceed {int(target_words * 1.1)} total spoken words.
2. Break the story into exactly {scene_count} sequential scenes, with {words_per_scene - 8} to {words_per_scene + 8} spoken words per scene (concise, punchy 2-4 sentence paragraphs).
3. Scene 1 MUST open in sentence 1 with the single weirdest physical clue or contradiction (NEVER start with a dry date/year textbook intro like "In 1872..."). Keep viewers locked past 0:30.
4. Write natural, vivid spoken prose with rhythmic pacing (no stage directions, no "[pause]" brackets, no bullet points, no markdown inside narration).
5. Each scene needs:
   - `image_prompt`: a richly detailed 16:9 visual prompt for keyframe art (setting, lighting, composition, mood — no text/letters).
   - `search_keywords`: 2 to 3 concrete visual keywords (e.g., "Mary Celeste ship", "Atlantic ocean storm", "iceberg ship") to retrieve real archival photos/paintings on Wikimedia Commons.
   - `video_prompt`: a dynamic action & camera-movement prompt describing continuous motion matching the narration (e.g., waves crashing, character walking, lantern swinging, camera tracking forward) for AI video generation.
   - `motion_effects`: 1 to 3 matching atmospheric effect tags chosen from ["rain", "fog", "dust", "smoke", "birds", "flare", "lantern_flicker", "lighthouse_beam", "spray", "ship_bob", "camera_shake", "water_shimmer"].
6. Alternate `camera_motion` thoughtfully across scenes using only: "zoom_in", "zoom_out", "pan_left", "pan_right".
7. Set `slug` to "{story_slug}" and `target_minutes` to {minutes:.1f}.
8. Search-optimized YouTube packaging:
   - `title`: Under 64 characters. Lead with a universal, high-curiosity mystery or survival hook alongside the core subject so viewers unfamiliar with the name still click (e.g., "Left Alone in the Arctic for 2 Years: Ada Blackjack").
   - `short_title`: 36 to 54 characters (do NOT include #Shorts). MUST include the core searchable subject name PLUS a scroll-stopping hook so Shorts Search and Shorts Feed both classify it accurately.
   - `short_hook_narration`: Strictly 55 to 70 spoken words (~18-24 seconds) engineered for 80%+ Shorts Stayed-to-watch retention! First sentence MUST be 6-10 jarring words with an immediate visual contradiction (NEVER start with a date, year, or slow intro like "In 1948..."). Follow with 2 rapid twists, ending with "Watch the full mystery on my channel now."
   - `thumbnail_text`: Strictly 2 to 4 punchy uppercase words creating urgent curiosity (e.g., "FOUND EMPTY", "72 SECONDS", "115 VANISHED") — never repeat the full title.
   - `engagement_question`: A 1-sentence question for viewers to debate in the comments.
   - Include a keyword-rich SEO `description`, 10-15 relevant `tags` (incorporating the YouTube Autocomplete terms above), and a dramatic `thumbnail_prompt`.
""".strip()

    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=90_000),
    )
    models_to_try = [config.script.gemini_model]
    for fallback in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
        if fallback not in models_to_try:
            models_to_try.append(fallback)

    last_err: Exception | None = None
    interaction = None
    for model_name in models_to_try:
        try:
            interaction = client.interactions.create(
                model=model_name,
                input=prompt,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": StoryProject.model_json_schema(),
                },
                store=False,
            )
            break
        except Exception as exc:
            last_err = exc
            print(f"Script model {model_name} unavailable ({type(exc).__name__}), trying fallback...")

    if interaction is None:
        raise RuntimeError(f"All Gemini script models failed: {last_err}")

    project = StoryProject.model_validate_json(interaction.output_text)
    if not project.slug:
        project.slug = story_slug
    return project
