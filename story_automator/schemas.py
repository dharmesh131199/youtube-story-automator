"""Core data models for the YouTube story automation pipeline."""

from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class VideoConfig(BaseModel):
    provider: Literal["motion-fx", "gemini-omni", "directory", "ken-burns"] = "motion-fx"
    width: int = 1280
    height: int = 720
    fps: int = 24
    preset: str = "veryfast"
    crf: int = 22
    scene_pause_seconds: float = 0.6
    crossfade_seconds: float = 0.5
    ken_burns_zoom: float = 1.08
    burn_subtitles: bool = True
    chapter_cards: bool = True
    generate_short: bool = True
    short_max_seconds: float = 48.0
    render_workers: int = 2
    gemini_model: str = "gemini-omni-1.2-flash"
    gemini_resolution: Literal["360p", "720p", "1080p", "4k"] = "720p"
    use_image_first_frame: bool = True


class VoiceConfig(BaseModel):
    provider: Literal["edge-tts", "gemini"] = "edge-tts"
    edge_voice: str = "en-US-BrianNeural"
    edge_rate: str = "-4%"
    edge_pitch: str = "-2Hz"
    gemini_model: str = "gemini-3.8-flash-tts"
    gemini_voice: str = "Charon"
    gemini_style: str = "warm, gripping documentary storyteller with measured dramatic pacing"


class ScriptConfig(BaseModel):
    provider: Literal["gemini", "file"] = "gemini"
    gemini_model: str = "gemini-3.5-flash-lite"
    tone: str = "cinematic documentary storytelling"
    audience: str = "curious general YouTube audience"


class ImageConfig(BaseModel):
    provider: Literal["wikimedia", "gemini", "directory", "fallback"] = "wikimedia"
    gemini_model: str = "gemini-nano-banana-2.1"
    aspect_ratio: str = "16:9"
    image_size: str = "2K"
    style_prompt: str = (
        "cinematic atmospheric digital painting, dramatic moody lighting, "
        "rich painterly textures, ultra-detailed widescreen film still, no text or watermarks"
    )


class AudioBedConfig(BaseModel):
    enabled: bool = True
    mood: Literal["mystery", "history", "calm", "scifi"] = "mystery"
    volume: float = 0.10
    fade_seconds: float = 3.0


class ChannelConfig(BaseModel):
    channel_name: str = "Chronicles & Curiosities"
    target_duration_minutes: float = 6.0
    video: VideoConfig = Field(default_factory=VideoConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    script: ScriptConfig = Field(default_factory=ScriptConfig)
    images: ImageConfig = Field(default_factory=ImageConfig)
    audio_bed: AudioBedConfig = Field(default_factory=AudioBedConfig)


class StoryScene(BaseModel):
    scene_number: int
    chapter_title: str = Field(description="Short YouTube chapter title for this beat.")
    narration: str = Field(description="Spoken narration text for this scene (50-85 words).")
    image_prompt: str = Field(description="Detailed visual scene prompt for 16:9 illustration.")
    search_keywords: Optional[str] = Field(
        default=None,
        description="2 to 3 clean historical/visual search terms for free-tier Wikimedia Commons photos/paintings.",
    )
    video_prompt: Optional[str] = Field(
        default=None,
        description="Action & camera-motion prompt for AI video generation (Gemini Omni 1.2 Flash).",
    )
    camera_motion: Literal["zoom_in", "zoom_out", "pan_left", "pan_right"] = "zoom_in"
    motion_effects: List[str] = Field(
        default_factory=list,
        description=(
            "Script-matched local animation layers when using motion-fx: "
            "rain, fog, dust, smoke, birds, flare, lantern_flicker, "
            "lighthouse_beam, spray, ship_bob, camera_shake, water_shimmer."
        ),
    )
    mood_cue: Optional[str] = None
    image_file: Optional[str] = None
    video_file: Optional[str] = None


class StoryProject(BaseModel):
    slug: str
    title: str
    short_title: Optional[str] = Field(
        default=None,
        description="Punchy scroll-stopping title under 52 chars for the paired #Shorts teaser (distinct from main title).",
    )
    short_hook_narration: Optional[str] = Field(
        default=None,
        description="High-retention 55-75 word (~22-30s) spoken script specifically for the 9:16 Short with an instant hook, rapid twist, and CTA to watch the full video.",
    )
    thumbnail_text: Optional[str] = Field(
        default=None,
        description="2 to 4 bold uppercase words for the thumbnail hook (do NOT repeat the full title).",
    )
    hook: str
    description: str
    tags: List[str]
    thumbnail_prompt: str
    engagement_question: Optional[str] = Field(
        default=None,
        description="Short thought-provoking question for viewers to answer in comments.",
    )
    target_minutes: float = 6.0
    scenes: List[StoryScene]


class TopicItem(BaseModel):
    topic: str
    slug: Optional[str] = None
    target_minutes: float = 6.0
    tone: Optional[str] = None
    story_file: Optional[str] = None
    images_dir: Optional[str] = None
    videos_dir: Optional[str] = None
