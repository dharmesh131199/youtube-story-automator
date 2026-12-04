# YouTube 5–10 Minute Story Automation

Automated pipeline that turns a topic (or a structured `story.json`) into a complete **5–10 minute 16:9 YouTube story video** with AI/custom illustrations, neural voiceover, Ken Burns motion, burned-in + SRT subtitles, procedural ambient music bed, YouTube chapters, and thumbnail.

## Features
- **Script Generation (`script_generator.py`)**: Uses Gemini Free Tier (`gemini-3.5-flash-lite` by default, with automatic fallback) via `google-genai` Interactions API to write a ~750–1,500 word story split into 12–24 paced visual scenes, or loads an offline `story.json`.
- **Visuals (`image_provider.py`)**: Free-tier **Wikimedia Commons** high-res landscape archival/documentary imagery (`wikimedia`, default), local `--images-dir`, or Gemini (`gemini-nano-banana-2.1` on paid tier), with an automatic Pillow storyboard fallback; also composites `thumbnail.png`.
- **Video Animation (`video_provider.py` + `motion_fx.py`)**:
  - `gemini-omni`: Generates true AI animated video clips per scene with **Gemini Omni 1.2 Flash** (`gemini-omni-1.2-flash`), optionally seeded from keyframe images and auto-extended up to 30s per scene.
  - `directory`: Uses pre-generated `.mp4` clips (`--videos-dir`).
  - `motion-fx` *(default local/free mode)*: Animates every scene to match script cues (falling rain, drifting sea fog, rolling waves/ship sway, billowing smoke, gliding seabirds, arcing distress flare, flickering lantern light, sweeping lighthouse beam, dust motes, storm camera shake, and sliding chapter lower-thirds) with smooth `xfade` cross-dissolves.
- **Voiceover & Subtitles (`voice_provider.py`)**: Free neural voiceover via `edge-tts` (default `en-US-BrianNeural`, with automatic retry & fallback voices) or Gemini 3.8 Flash TTS (`gemini-3.8-flash-tts`), exporting exact `.srt` subtitles.
- **Video Assembly (`video_composer.py` + `audio_bed.py`)**: Cross-dissolved animated scene clips locked to exact voiceover timing, copyright-free procedural ambient score, burned-in captions, YouTube `chapters.txt`, `thumbnail.png`, and `youtube_metadata.json`.
- **Batch Queue (`batch` command)**: Process `topics.json` unattended and skip already-rendered videos.

## Quick Start

### 1. Run the included 5–6 minute Demo
```powershell
python -m story_automator run --story-file stories/demo_flannan_isles/story.json --images-dir stories/demo_flannan_isles/images --out output
```

### 2. Generate a brand-new 5–10 minute story automatically with Gemini
Set your Gemini API key once:
```powershell
# Fully automated topic-to-video with Gemini script + images + Gemini Omni 1.2 Flash AI video
$env:GEMINI_API_KEY="your-api-key"
python -m story_automator run --topic "The Lost Library of Alexandria" --minutes 7.5 --video-provider gemini-omni --out output
```

### 3. Batch-produce multiple scheduled channel episodes
```powershell
python -m story_automator batch --topics-file topics.example.json --out output
```

### 4. New Channel Setup, Multi-Gmail Auth & Daily Midnight 5-Video Upload
See [channel/CHANNEL_KIT.md](channel/CHANNEL_KIT.md) for the complete channel branding kit (`channel/branding/avatar.png`, `channel/branding/banner.png`, `channel/channel_profile.json`, and 25 starter topics in `channel/topics_queue.json`).

```powershell
# Preview tonight's 5 scheduled midnight slots
python -m story_automator daily-run --dry-run

# Link dharmesh.qtonz.dev@gmail.com's YouTube channel (prints URL for Incognito / Chrome profile)
python -m story_automator youtube-auth --profile dharmesh-qtonz-dev --no-browser
python -m story_automator youtube-whoami --profile dharmesh-qtonz-dev

# Register Windows Task Scheduler to run daily at 00:00 (midnight)
powershell -ExecutionPolicy Bypass -File .\setup_midnight_schedule.ps1
```

### 4. Useful CLI options
- `--voice en-GB-RyanNeural` (run `python -m story_automator list-voices` to browse voices)
- `--width 1920 --height 1080 --fps 30` for 1080p production renders
- `--no-subtitles` to omit burned-in captions (still outputs `subtitles.srt` for YouTube CC)
- `--no-music` to disable the ambient background bed
