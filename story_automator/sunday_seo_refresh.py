"""Weekly Sunday SEO refresher for existing low-view YouTube videos (no new uploads)."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from pydantic import BaseModel, Field

from .daily_scheduler import ChannelProfile
from .image_provider import _fetch_wikimedia_image, create_youtube_thumbnail
from .schemas import StoryProject, StoryScene
from .seo_optimizer import ensure_short_entity_title, optimize_and_score_metadata, research_topic_seo
from .youtube_uploader import load_credentials, post_engagement_comment


class RefreshedMetadata(BaseModel):
    new_title: str = Field(description="Fresh, search-optimized clickable title under 68 chars.")
    hook_paragraph: str = Field(description="Strong 2-3 sentence SEO opening paragraph containing primary keywords.")
    thumbnail_text: str = Field(description="2 to 4 bold uppercase words for high-CTR thumbnail hook.")
    engagement_question: str = Field(description="1-sentence question to encourage viewer comments.")
    tags: List[str] = Field(description="12-16 relevant search tags.")


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _is_short_video(snippet: Dict[str, Any], content_details: Dict[str, Any]) -> bool:
    title = (snippet.get("title") or "").lower()
    if "#shorts" in title:
        return True
    dur = content_details.get("duration", "")
    # ISO-8601 duration like PT48S or PT1M2S
    m = re.fullmatch(r"PT(?:(\d+)M)?(?:(\d+)S)?", dur)
    if m:
        mins = int(m.group(1) or 0)
        secs = int(m.group(2) or 0)
        if 0 < (mins * 60 + secs) <= 62:
            return True
    return False


def _split_chapters_and_footer(description: str) -> tuple[str, str]:
    """Preserve existing Chapters block and channel footer verbatim when refreshing intro SEO."""
    marker_idx = description.find("\nChapters:\n")
    if marker_idx == -1 and description.startswith("Chapters:\n"):
        marker_idx = 0
    if marker_idx != -1:
        return description[:marker_idx].strip(), description[marker_idx:].strip()

    footer_idx = description.find("\n---\n")
    if footer_idx != -1:
        return description[:footer_idx].strip(), description[footer_idx:].strip()

    return description.strip(), ""


def _generate_refreshed_seo(
    current_title: str,
    intro_desc: str,
    is_short: bool,
    views: int,
    research_kws: List[str],
    competitors: List[str],
) -> RefreshedMetadata:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")

    from google import genai
    from google.genai import types

    kind_note = (
        "This is a vertical YouTube Short; `new_title` must stay under 56 chars, MUST include the searchable subject name plus a scroll-stopping hook (do NOT include #Shorts, it will be appended)."
        if is_short
        else "This is a 5-10 min long-form documentary; `new_title` must stay under 68 chars and lead with the searchable subject + curiosity hook."
    )

    prompt = f"""
You are a YouTube growth & SEO specialist reviving an existing video that currently has only {views} views.
Current title: {current_title}
Current intro description: {intro_desc[:500]}
{kind_note}

Real YouTube Search Autocomplete phrases viewers search:
{', '.join(research_kws[:10]) or current_title}

High-performing competitor titles for inspiration (write a sharper, distinct angle):
{chr(10).join('- ' + c for c in competitors) or '- (none)'}

Generate a refreshed SEO package that avoids repeating the exact weak phrasing of the current title while targeting real search queries.
""".strip()

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=60_000))
    last_err: Exception | None = None
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen"):
        try:
            inter = client.interactions.create(
                model=model_name,
                input=prompt,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": RefreshedMetadata.model_json_schema(),
                },
                store=False,
            )
            return RefreshedMetadata.model_validate_json(inter.output_text)
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Failed refreshing SEO via Gemini: {last_err}")


def run_sunday_seo_refresh(
    profile_path: Path,
    refresh_history_path: Path,
    credentials_root: Path = Path("credentials"),
    max_videos: int = 5,
    max_views_threshold: int = 100,
    min_age_hours: int = 48,
    cooldown_days: int = 14,
    refresh_thumbnails: bool = True,
    dry_run: bool = False,
) -> List[Dict[str, Any]]:
    """Find existing public videos with low views and update their title/description/tags SEO."""
    profile = ChannelProfile.model_validate_json(profile_path.read_text(encoding="utf-8"))
    creds = load_credentials(profile.profile_name, credentials_root)
    yt = build("youtube", "v3", credentials=creds)

    ch_resp = yt.channels().list(part="contentDetails", mine=True).execute()
    items = ch_resp.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel found on authenticated profile.")

    uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    video_ids: List[str] = []
    req = yt.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=50)
    while req and len(video_ids) < 100:
        res = req.execute()
        video_ids.extend(it["contentDetails"]["videoId"] for it in res.get("items", []))
        req = yt.playlistItems().list_next(req, res)

    if not video_ids:
        print("No videos found on channel.")
        return []

    history: List[Dict[str, Any]] = []
    if refresh_history_path.exists():
        history = json.loads(refresh_history_path.read_text(encoding="utf-8"))

    now_utc = datetime.now(timezone.utc)
    cooldown_cutoff = now_utc - timedelta(days=cooldown_days)
    latest_by_vid: Dict[str, Dict[str, Any]] = {}
    for h in history:
        vid_h = h.get("video_id")
        if vid_h:
            latest_by_vid[vid_h] = h

    def _needs_thumb_retry(v_obj: Dict[str, Any]) -> bool:
        vid_v = v_obj["id"]
        is_sh = _is_short_video(v_obj.get("snippet", {}), v_obj.get("contentDetails", {}))
        v_views = int(v_obj.get("statistics", {}).get("viewCount", 0))
        prev = latest_by_vid.get(vid_v)
        return bool(refresh_thumbnails and not is_sh and v_views < 50 and prev is not None and not prev.get("thumbnail_refreshed", False))

    recently_refreshed = set()
    for vid_h, rec in latest_by_vid.items():
        ref_dt = _parse_iso_dt(rec.get("refreshed_at")) or datetime.min.replace(tzinfo=timezone.utc)
        if ref_dt > cooldown_cutoff:
            recently_refreshed.add(vid_h)

    # Fetch video details in batches of 50
    candidates: List[Dict[str, Any]] = []
    for start in range(0, len(video_ids), 50):
        batch_ids = video_ids[start : start + 50]
        v_resp = yt.videos().list(
            part="snippet,status,contentDetails,statistics",
            id=",".join(batch_ids),
        ).execute()
        for v in v_resp.get("items", []):
            vid = v["id"]
            if v.get("status", {}).get("privacyStatus") != "public":
                continue
            if vid in recently_refreshed and not _needs_thumb_retry(v):
                continue
            pub_dt = _parse_iso_dt(v.get("snippet", {}).get("publishedAt"))
            if pub_dt and (now_utc - pub_dt) < timedelta(hours=min_age_hours):
                continue
            views = int(v.get("statistics", {}).get("viewCount", 0))
            if views > max_views_threshold:
                continue
            candidates.append(v)

    # Prioritize missing-thumbnail retries first, then lowest views, then oldest
    candidates.sort(
        key=lambda v: (
            0 if _needs_thumb_retry(v) else 1,
            int(v.get("statistics", {}).get("viewCount", 0)),
            v.get("snippet", {}).get("publishedAt", ""),
        )
    )
    selected = candidates[:max_videos]
    print(f"Found {len(candidates)} low-view eligible public videos; processing top {len(selected)} (dry_run={dry_run}).")

    results: List[Dict[str, Any]] = []
    scratch_dir = Path("output/_sunday_seo_thumbs")
    used_urls = set()

    for v in selected:
        vid = v["id"]
        sn = v["snippet"]
        cd = v["contentDetails"]
        views = int(v.get("statistics", {}).get("viewCount", 0))
        old_title = sn.get("title", "")
        old_desc = sn.get("description", "")
        is_short = _is_short_video(sn, cd)

        if dry_run:
            results.append(
                {
                    "video_id": vid,
                    "is_short": is_short,
                    "views": views,
                    "current_title": old_title,
                    "status": "DRY_RUN",
                }
            )
            continue

        intro_only, preserved_tail = _split_chapters_and_footer(old_desc)
        research = research_topic_seo(old_title.replace("#Shorts", "").strip())
        refreshed = _generate_refreshed_seo(
            current_title=old_title,
            intro_desc=intro_only,
            is_short=is_short,
            views=views,
            research_kws=research.autocomplete_keywords,
            competitors=research.competitor_titles,
        )

        raw_new_title = refreshed.new_title.replace("#Shorts", "").strip()
        candidate_tags = list(dict.fromkeys((["Shorts"] if is_short else []) + refreshed.tags))
        if is_short:
            candidate_title = ensure_short_entity_title(raw_new_title, research)
        else:
            candidate_title = raw_new_title[:68]

        combined_body = refreshed.hook_paragraph.strip()
        if preserved_tail:
            combined_body = f"{combined_body}\n\n{preserved_tail}"
        if is_short:
            combined_body = re.sub(r"https?://(?:www\.)?youtube\.com/watch\S*", "", combined_body).strip()
            if len(combined_body) < 220:
                combined_body = (
                    f"{combined_body}\n\n"
                    f"Watch the full documentary breakdown on {profile.channel_name}!"
                ).strip()

        opt_title, opt_desc, opt_tags, seo_score, _notes = optimize_and_score_metadata(
            title=candidate_title,
            description=combined_body,
            tags=candidate_tags,
            research=research,
            engagement_question=refreshed.engagement_question,
        )
        if is_short:
            opt_title = f"{opt_title[:58].rstrip()} #Shorts"
            if "#shorts" not in opt_desc.lower():
                opt_desc = f"{opt_desc}\n#Shorts"
            if "Shorts" not in opt_tags:
                opt_tags = ["Shorts", *opt_tags][:20]

        new_snippet = {
            "title": opt_title[:100],
            "description": opt_desc[:4950],
            "tags": opt_tags,
            "categoryId": sn.get("categoryId", profile.category_id),
            "defaultLanguage": sn.get("defaultLanguage", profile.default_language),
        }
        yt.videos().update(part="snippet", body={"id": vid, "snippet": new_snippet}).execute()
        print(f"Updated SEO [{vid}] ({views} views, score={seo_score}/100): '{old_title}' -> '{new_snippet['title']}'")

        comment_count = int(v.get("statistics", {}).get("commentCount", 0))
        comment_posted = False
        if comment_count == 0 and refreshed.engagement_question.strip():
            comment_body = (
                f"{refreshed.engagement_question.strip()}\n\n"
                "Explore more unexplained documentaries on Archive of the Unexplained!"
            )
            comment_posted = post_engagement_comment(yt, vid, comment_body)
            if comment_posted:
                print(f"   Posted starter discussion comment on {vid}")

        thumb_updated = False
        if refresh_thumbnails and not is_short and views < 50:
            hero_path = scratch_dir / f"{vid}_hero.png"
            thumb_path = scratch_dir / f"{vid}_thumb.png"
            sc = StoryScene(
                scene_number=1,
                chapter_title=new_snippet["title"],
                narration="",
                image_prompt="",
                search_keywords=research.primary_keyword,
            )
            if _fetch_wikimedia_image(sc, new_snippet["title"], hero_path, used_urls):
                proj = StoryProject(
                    slug=vid,
                    title=new_snippet["title"],
                    thumbnail_text=refreshed.thumbnail_text,
                    hook="",
                    description="",
                    tags=[],
                    thumbnail_prompt="",
                    scenes=[],
                )
                create_youtube_thumbnail(proj, hero_path, thumb_path, mood="mystery")
                try:
                    yt.thumbnails().set(
                        videoId=vid,
                        media_body=MediaFileUpload(str(thumb_path), mimetype="image/png"),
                    ).execute()
                    thumb_updated = True
                    print(f"   Refreshed thumbnail for {vid} ('{refreshed.thumbnail_text}')")
                except HttpError as err:
                    print(f"   Thumbnail refresh skipped for {vid} ({err.resp.status})")

        rec = {
            "video_id": vid,
            "is_short": is_short,
            "views_before": views,
            "old_title": old_title,
            "new_title": new_snippet["title"],
            "thumbnail_refreshed": thumb_updated,
            "comment_posted": comment_posted,
            "seo_score": seo_score,
            "refreshed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        history.append(rec)
        results.append(rec)

    if not dry_run and results:
        refresh_history_path.parent.mkdir(parents=True, exist_ok=True)
        refresh_history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")

    return results
