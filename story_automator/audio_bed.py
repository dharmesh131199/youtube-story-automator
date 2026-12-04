"""Procedural copyright-free ambient music bed generator using stdlib wave/math."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path
from typing import Dict, List


MOOD_CHORDS: Dict[str, List[List[float]]] = {
    # Frequencies in Hz for gentle, cinematic slow chord progressions
    "mystery": [
        [146.83, 220.00, 261.63, 329.63],  # Dm9
        [130.81, 196.00, 246.94, 293.66],  # Cmaj9/G
        [110.00, 164.81, 220.00, 261.63],  # Am
        [116.54, 174.61, 220.00, 293.66],  # Bbmaj7
    ],
    "history": [
        [130.81, 196.00, 246.94, 329.63],  # Cmaj7
        [110.00, 164.81, 220.00, 293.66],  # Am9
        [146.83, 220.00, 261.63, 349.23],  # Dm7
        [98.00, 146.83, 196.00, 246.94],   # G
    ],
    "calm": [
        [174.61, 220.00, 261.63, 329.63],  # Fmaj7
        [130.81, 196.00, 246.94, 329.63],  # Cmaj7
        [146.83, 220.00, 261.63, 329.63],  # Dm9
        [164.81, 246.94, 293.66, 392.00],  # Em7
    ],
    "scifi": [
        [110.00, 164.81, 246.94, 329.63],  # Asus2
        [123.47, 185.00, 246.94, 369.99],  # Bsus2
        [98.00, 146.83, 220.00, 293.66],   # Gsus2
        [110.00, 164.81, 233.08, 329.63],  # A dim color
    ],
}


def generate_ambient_bed(
    output_path: Path,
    duration_seconds: float,
    mood: str = "mystery",
    fade_seconds: float = 3.0,
    sample_rate: int = 22050,
) -> Path:
    """Generate a smooth, loop-free ambient pad WAV file for background scoring.

    Uses soft detuned sine harmonics with slow LFO breathing and chord crossfades
    so it sits cleanly beneath voiceover without harsh frequencies.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    chords = MOOD_CHORDS.get(mood, MOOD_CHORDS["mystery"])
    chord_duration = 12.0
    total_samples = max(1, int(duration_seconds * sample_rate))
    fade_samples = min(int(fade_seconds * sample_rate), total_samples // 4)

    # Precompute 1-second chunked writing to keep memory low and speed fast.
    chunk_size = sample_rate
    two_pi = 2.0 * math.pi

    with wave.open(str(output_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)

        for start_idx in range(0, total_samples, chunk_size):
            end_idx = min(total_samples, start_idx + chunk_size)
            frames = bytearray()
            for i in range(start_idx, end_idx):
                t = i / sample_rate
                chord_pos = t / chord_duration
                idx_a = int(chord_pos) % len(chords)
                idx_b = (idx_a + 1) % len(chords)
                frac = chord_pos - math.floor(chord_pos)

                # Smooth crossfade during last 30% of each chord bar
                blend = 0.0
                if frac > 0.70:
                    x = (frac - 0.70) / 0.30
                    blend = 0.5 - 0.5 * math.cos(math.pi * x)

                # Slow breathing envelope + subtle shimmer
                lfo = 0.80 + 0.20 * math.sin(two_pi * 0.11 * t)
                val_a = 0.0
                for n, freq in enumerate(chords[idx_a]):
                    weight = 0.34 if n == 0 else (0.24 if n == 1 else 0.16)
                    val_a += weight * math.sin(two_pi * freq * t + 0.2 * n)
                    val_a += (weight * 0.25) * math.sin(two_pi * (freq * 1.003) * t)

                val_b = 0.0
                if blend > 0.0:
                    for n, freq in enumerate(chords[idx_b]):
                        weight = 0.34 if n == 0 else (0.24 if n == 1 else 0.16)
                        val_b += weight * math.sin(two_pi * freq * t + 0.2 * n)
                        val_b += (weight * 0.25) * math.sin(two_pi * (freq * 1.003) * t)

                sample = ((1.0 - blend) * val_a + blend * val_b) * lfo

                # Fade-in / fade-out envelope
                if i < fade_samples and fade_samples > 0:
                    sample *= i / fade_samples
                elif i > total_samples - fade_samples and fade_samples > 0:
                    sample *= (total_samples - i) / fade_samples

                pcm = max(-32767, min(32767, int(sample * 14000)))
                frames.extend(struct.pack("<h", pcm))

            wf.writeframes(bytes(frames))

    return output_path
