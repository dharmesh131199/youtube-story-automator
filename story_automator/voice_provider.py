"""Voiceover synthesis (Edge TTS neural voices or Gemini 3.8 Flash TTS) + subtitle cues."""

from __future__ import annotations

import asyncio
import base64
import os
import re
import time
from pathlib import Path
from typing import List, Optional, Tuple

import edge_tts

from .schemas import ChannelConfig, StoryScene
from .video_composer import probe_media_duration


SubtitleCue = Tuple[float, float, str]

FALLBACK_EDGE_VOICES = [
    "en-US-BrianNeural",
    "en-GB-RyanNeural",
    "en-US-GuyNeural",
    "en-US-ChristopherNeural",
]


def _split_caption_chunks(text: str, start: float, end: float, max_words: int = 10) -> List[SubtitleCue]:
    """Split a long sentence cue into crisp, readable 1-2 line YouTube captions."""
    words = text.strip().split()
    if not words:
        return []
    if len(words) <= max_words:
        return [(start, end, " ".join(words))]

    chunks: List[List[str]] = []
    for i in range(0, len(words), max_words):
        chunks.append(words[i : i + max_words])

    total_chars = sum(sum(len(w) + 1 for w in c) for c in chunks)
    dur = max(0.5, end - start)
    cues: List[SubtitleCue] = []
    cursor = start
    for chunk in chunks:
        weight = sum(len(w) + 1 for w in chunk) / max(1, total_chars)
        seg_dur = dur * weight
        cues.append((cursor, cursor + seg_dur, " ".join(chunk)))
        cursor += seg_dur
    return cues


def _fallback_cues_from_text(
    text: str,
    duration: float,
    max_words: int = 10,
) -> List[SubtitleCue]:
    """Proportionally time sentence chunks across the audio duration if no boundary events arrived."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    if not sentences:
        return []
    total_chars = sum(len(s) for s in sentences)
    cues: List[SubtitleCue] = []
    cursor = 0.0
    for sent in sentences:
        seg_dur = duration * (len(sent) / max(1, total_chars))
        cues.extend(_split_caption_chunks(sent, cursor, cursor + seg_dur, max_words=max_words))
        cursor += seg_dur
    return cues


async def _synthesize_edge_async(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    output_mp3: Path,
    max_words: int = 10,
) -> List[SubtitleCue]:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    audio_bytes = bytearray()
    raw_cues: List[SubtitleCue] = []

    async for msg in communicate.stream():
        if msg["type"] == "audio":
            audio_bytes.extend(msg["data"])
        elif msg["type"] in ("SentenceBoundary", "WordBoundary"):
            start_s = msg["offset"] / 10_000_000.0
            end_s = (msg["offset"] + msg["duration"]) / 10_000_000.0
            raw_cues.append((start_s, end_s, msg["text"]))

    if not audio_bytes:
        raise RuntimeError(f"Edge TTS returned empty audio for voice {voice}")

    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    output_mp3.write_bytes(bytes(audio_bytes))

    cues: List[SubtitleCue] = []
    for s, e, txt in raw_cues:
        cues.extend(_split_caption_chunks(txt, s, e, max_words=max_words))
    return cues


def _synthesize_edge_with_retry(
    text: str,
    output_mp3: Path,
    config: ChannelConfig,
    rate_override: Optional[str] = None,
    max_words: int = 10,
) -> Tuple[float, List[SubtitleCue]]:
    voices_to_try = [config.voice.edge_voice] + [
        v for v in FALLBACK_EDGE_VOICES if v != config.voice.edge_voice
    ]
    last_error: Exception | None = None
    effective_rate = rate_override or config.voice.edge_rate

    for voice in voices_to_try:
        for attempt in range(3):
            try:
                cues = asyncio.run(
                    _synthesize_edge_async(
                        text=text,
                        voice=voice,
                        rate=effective_rate,
                        pitch=config.voice.edge_pitch,
                        output_mp3=output_mp3,
                        max_words=max_words,
                    )
                )
                dur = probe_media_duration(output_mp3)
                if not cues:
                    cues = _fallback_cues_from_text(text, dur, max_words=max_words)
                return dur, cues
            except Exception as exc:
                last_error = exc
                time.sleep(1.0 * (attempt + 1))

    raise RuntimeError(f"All Edge TTS attempts failed: {last_error}")


def _synthesize_gemini_tts(
    scene: StoryScene,
    output_wav: Path,
    config: ChannelConfig,
) -> Tuple[float, List[SubtitleCue]]:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set for Gemini TTS.")

    from google import genai

    client = genai.Client(
        api_key=api_key,
        http_options={"api_version": "v1beta"},
    )
    style = scene.mood_cue or config.voice.gemini_style
    interaction = client.interactions.create(
        model=config.voice.gemini_model,
        input=[
            {
                "type": "user_input",
                "content": [
                    {
                        "type": "text",
                        "text": scene.narration,
                        "annotations": [
                            {
                                "type": "speech_metadata",
                                "style": style,
                            }
                        ],
                    }
                ],
            }
        ],
        response_format={"type": "audio"},
        generation_config={
            "speech_config": [
                {"voice": config.voice.gemini_voice},
            ]
        },
        store=False,
    )
    if not interaction.output_audio or not interaction.output_audio.data:
        raise RuntimeError(f"Gemini TTS returned no audio for scene {scene.scene_number}.")

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    output_wav.write_bytes(base64.b64decode(interaction.output_audio.data))
    dur = probe_media_duration(output_wav)
    cues = _fallback_cues_from_text(scene.narration, dur)
    return dur, cues


def synthesize_scene_audio(
    scene: StoryScene,
    work_dir: Path,
    config: ChannelConfig,
    overwrite: bool = False,
) -> Tuple[Path, float, List[SubtitleCue]]:
    """Synthesize voiceover for a single scene and return (audio_path, duration_s, cues)."""
    audio_dir = work_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    if config.voice.provider == "gemini" and os.environ.get("GEMINI_API_KEY"):
        out_path = audio_dir / f"scene_{scene.scene_number:02d}.wav"
        if out_path.exists() and not overwrite:
            dur = probe_media_duration(out_path)
            return out_path, dur, _fallback_cues_from_text(scene.narration, dur)
        dur, cues = _synthesize_gemini_tts(scene, out_path, config)
        return out_path, dur, cues

    out_path = audio_dir / f"scene_{scene.scene_number:02d}.mp3"
    if out_path.exists() and not overwrite:
        dur = probe_media_duration(out_path)
        return out_path, dur, _fallback_cues_from_text(scene.narration, dur)

    dur, cues = _synthesize_edge_with_retry(scene.narration, out_path, config)
    return out_path, dur, cues


def synthesize_text_audio(
    text: str,
    out_path: Path,
    config: ChannelConfig,
    rate_override: Optional[str] = "+6%",
    max_words: int = 3,
    overwrite: bool = False,
) -> Tuple[Path, float, List[SubtitleCue]]:
    """Synthesize arbitrary spoken narration text (e.g. a dedicated Short script)."""
    if out_path.exists() and not overwrite:
        dur = probe_media_duration(out_path)
        return out_path, dur, _fallback_cues_from_text(text, dur, max_words=max_words)
    dur, cues = _synthesize_edge_with_retry(
        text, out_path, config, rate_override=rate_override, max_words=max_words
    )
    return out_path, dur, cues
