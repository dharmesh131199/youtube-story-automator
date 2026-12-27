# AGENTS.md — YouTube Story Automator

Context and operational notes for coding agents working in `dharmesh131199/youtube-story-automator`.

## Overview
Automated pipeline that turns queued topics into illustrated documentary YouTube videos (plus 9:16 hook Shorts), uploads them with scheduled `publishAt` timestamps, and runs a weekly SEO refresh on existing low-view videos.

- **Channel:** `Archive of the Unexplained` (`@archiveoftheunexplained-t1x`)
- **YouTube/Google profile:** `dharmesh-qtonz-dev` (`dharmesh.qtonz.dev@gmail.com`)
- **Current cadence (`channel/channel_profile.json`):** `videos_per_day: 1`, `upload_shorts: true`, `stagger_publish_hours: [22]`, `short_stagger_publish_hours: [19]`, `privacy_status: "private"`, `use_scheduled_publish: true`, `upload_captions: true`, `auto_playlist: true`
- **Default config (`config.example.json`):** `video.provider: "motion-fx"` (1280×720, 24 fps), `voice.provider: "edge-tts"` (`en-US-BrianNeural`), `script.provider: "gemini"` (`gemini-3.5-flash-lite`), `images.provider: "wikimedia"`

## Key Directories & Files
- `story_automator/cli.py` — CLI entry point (`run`, `batch`, `init-story`, `list-voices`, `youtube-auth`, `youtube-whoami`, `upload`, `daily-run`, `sunday-refresh`)
- `story_automator/pipeline.py` — End-to-end single-story build pipeline
- `story_automator/daily_scheduler.py` — Daily batch runner, queue management, and auto-refill
- `story_automator/sunday_seo_refresh.py` — Weekly existing-video title/description/tags/thumbnail SEO optimizer
- `story_automator/youtube_uploader.py` — OAuth2 credential loading/refresh, resumable video/thumbnail/caption upload, playlist assignment, and engagement comments
- `story_automator/seo_optimizer.py` — YouTube autocomplete SEO helpers and metadata scoring
- `story_automator/image_provider.py`, `video_provider.py`, `motion_fx.py`, `video_composer.py`, `audio_bed.py`, `voice_provider.py`, `script_generator.py`, `schemas.py` — Media generation and assembly modules
- `channel/channel_profile.json` — Channel settings, cadence, default tags, footer
- `channel/topics_queue.json` — Upcoming topic queue (auto-refilled when below `min_queue_buffer`)
- `channel/published_history.json` — Uploaded video/Short history (updated by CI with `[skip ci]`)
- `channel/seo_refresh_history.json` — History of weekly SEO refreshes (updated by CI with `[skip ci]`)
- `CLOUD_SCHEDULER.md` — Cloud setup guide for GitHub Actions and Docker/VPS
- `channel/CHANNEL_KIT.md` — Branding kit, OAuth setup, and Windows Task Scheduler guide

## GitHub Actions Workflows
Both workflows require three repository secrets: `GEMINI_API_KEY`, `YOUTUBE_CLIENT_SECRET_JSON`, and `YOUTUBE_TOKEN_JSON`.

1. **Midnight YouTube Story Batch** (`.github/workflows/midnight-youtube-upload.yml`)
   - Schedule: `cron: "17 18 * * *"` (23:47 IST = 18:17 UTC)
   - Runs `youtube-whoami` preflight, executes `daily-run`, and commits/pushes `channel/published_history.json` and `channel/topics_queue.json` with `[skip ci]`.
2. **Sunday Existing-Video SEO Refresh** (`.github/workflows/sunday-seo-refresh.yml`)
   - Schedule: `cron: "23 4 * * 0"` (09:53 IST Sunday = 04:23 UTC Sunday)
   - Runs `youtube-whoami` preflight, executes `sunday-refresh`, and commits/pushes `channel/seo_refresh_history.json` with `[skip ci]`.

## Common Commands
```bash
# Preview daily batch without rendering/uploading
python -m story_automator daily-run --dry-run

# Verify linked YouTube channel
python -m story_automator youtube-whoami --profile dharmesh-qtonz-dev

# Re-authenticate locally (interactive browser sign-in required)
python -m story_automator youtube-auth --profile dharmesh-qtonz-dev --no-browser

# Preview weekly SEO refresh without modifying YouTube
python -m story_automator sunday-refresh --dry-run
```

## Security & Operational Gotchas
- Never commit `.env`, `credentials/`, `output/`, or `channel/logs/` (all in `.gitignore`). Never print or log secret values.
- **7-day OAuth expiry:** Google Cloud OAuth apps with Publishing status set to **Testing** issue refresh tokens that expire after 7 days (`invalid_grant: Token has been expired or revoked`). Switch Publishing status to **In production** in Google Cloud Console before regenerating `token.json` and updating `YOUTUBE_TOKEN_JSON`.
- **GitHub Actions bot commits:** CI commits history updates with `[skip ci]` to avoid recursion; pull/rebase before pushing local edits to `channel/*.json`.
- **No test suite yet:** There is currently no `tests/` directory or `pytest` dependency in `requirements.txt`. Verify Python edits with `python3 -m py_compile` and targeted mocked checks.

## Current Status (2026-12-27)
- Last successful midnight batch commit: `818b478` (2026-12-21).
- The 6 scheduled `Midnight YouTube Story Batch` runs from 2026-12-22 through 2026-12-26 failed at the `youtube-whoami` preflight with `invalid_grant` because `YOUTUBE_TOKEN_JSON` (last updated `2026-12-15T06:55:21Z`) expired.
- **Action needed from repo owner (interactive):** Switch the OAuth consent screen to **In production**, run `youtube-auth` + `youtube-whoami` locally as `dharmesh.qtonz.dev@gmail.com`, update `YOUTUBE_TOKEN_JSON` in GitHub Secrets, and manually re-run the workflow(s).
