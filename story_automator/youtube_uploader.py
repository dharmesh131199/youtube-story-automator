"""Multi-account YouTube Data API v3 OAuth & resumable video/thumbnail/caption uploader."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def _profile_paths(profile_name: str, credentials_root: Path) -> tuple[Path, Path]:
    prof_dir = credentials_root / profile_name
    return prof_dir / "client_secret.json", prof_dir / "token.json"


def load_credentials(
    profile_name: str,
    credentials_root: Path = Path("credentials"),
) -> Credentials:
    """Load and refresh cached OAuth2 credentials from disk or env (for cloud runners)."""
    client_secret, token_path = _profile_paths(profile_name, credentials_root)

    env_client = os.environ.get("YOUTUBE_CLIENT_SECRET_JSON")
    if env_client and not client_secret.exists():
        client_secret.parent.mkdir(parents=True, exist_ok=True)
        client_secret.write_text(env_client, encoding="utf-8")

    env_token = os.environ.get("YOUTUBE_TOKEN_JSON")
    if env_token and not token_path.exists():
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(env_token, encoding="utf-8")

    if not token_path.exists():
        raise FileNotFoundError(
            f"No OAuth token found for profile '{profile_name}' at {token_path}. "
            f"Run: python -m story_automator youtube-auth --profile {profile_name} --no-browser"
        )

    creds = Credentials.from_authorized_user_file(str(token_path), YOUTUBE_SCOPES)
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as err:
            message = (
                f"YouTube OAuth refresh token for profile '{profile_name}' has expired or been revoked ({err}). "
                "Google Cloud OAuth apps in 'Testing' mode expire refresh tokens after 7 days. "
                "Switch Publishing status to 'In production' in Google Cloud Console -> OAuth consent screen, "
                "then regenerate the token locally:\n"
                f"  python -m story_automator youtube-auth --profile {profile_name} --no-browser\n"
                f"  python -m story_automator youtube-whoami --profile {profile_name}\n"
                "and update the YOUTUBE_TOKEN_JSON GitHub Actions secret with the new token.json contents."
            )
            if os.environ.get("GITHUB_ACTIONS") == "true":
                single_line = " ".join(line.strip() for line in message.splitlines())
                print(f"::error title=YouTube OAuth token expired or revoked::{single_line}", flush=True)
            raise RuntimeError(message) from err
        token_path.write_text(creds.to_json(), encoding="utf-8")
    elif not creds or not creds.valid:
        raise RuntimeError(
            f"Credentials for profile '{profile_name}' are invalid. Re-authenticate with youtube-auth."
        )
    return creds


def authenticate_profile(
    profile_name: str,
    credentials_root: Path = Path("credentials"),
    open_browser: bool = True,
    login_hint: Optional[str] = "dharmesh.qtonz.dev@gmail.com",
) -> Dict[str, Any]:
    """Run OAuth2 sign-in for a specific Gmail/YouTube channel and verify channel identity."""
    client_secret, token_path = _profile_paths(profile_name, credentials_root)
    if not client_secret.exists():
        raise FileNotFoundError(
            f"Missing Google OAuth client secret at: {client_secret.resolve()}\n"
            "Download a Desktop App OAuth client JSON from Google Cloud Console and save it there."
        )

    token_path.parent.mkdir(parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), YOUTUBE_SCOPES)
    hint_note = f" ({login_hint})" if login_hint else ""
    auth_kwargs: Dict[str, Any] = {
        "port": 0,
        "open_browser": open_browser,
        "access_type": "offline",
        "prompt": "select_account consent",
        "authorization_prompt_message": (
            f"\nOpen this URL in an Incognito window or Chrome profile signed into {login_hint or 'your channel Gmail'}:\n{{url}}\n"
        ),
        "success_message": f"YouTube channel{hint_note} linked successfully! You may close this tab.",
    }
    if login_hint:
        auth_kwargs["login_hint"] = login_hint
    creds = flow.run_local_server(**auth_kwargs)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return get_authenticated_channel_info(profile_name, credentials_root)


def get_authenticated_channel_info(
    profile_name: str,
    credentials_root: Path = Path("credentials"),
) -> Dict[str, Any]:
    """Fetch the authenticated YouTube channel's title, handle, and ID."""
    creds = load_credentials(profile_name, credentials_root)
    youtube = build("youtube", "v3", credentials=creds)
    resp = youtube.channels().list(part="snippet,statistics", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        return {
            "profile": profile_name,
            "error": "Authenticated Google account has no YouTube channel created yet.",
        }
    ch = items[0]
    snippet = ch.get("snippet", {})
    stats = ch.get("statistics", {})
    return {
        "profile": profile_name,
        "channel_id": ch.get("id"),
        "title": snippet.get("title"),
        "custom_url": snippet.get("customUrl"),
        "subscribers": stats.get("subscriberCount"),
        "videos": stats.get("videoCount"),
    }


MOOD_PLAYLISTS = {
    "mystery": (
        "Maritime & Unexplained Mysteries",
        "True unsolved disappearances, ghost ships, and enduring historical riddles.",
    ),
    "history": (
        "Lost History & Ancient Civilizations",
        "Forgotten underground cities, lost colonies, and turning points of the ancient world.",
    ),
    "scifi": (
        "Strange Science & Space Enigmas",
        "Unexplained astronomical signals, atmospheric phenomena, and scientific anomalies.",
    ),
    "calm": (
        "True Survival & Expedition Epics",
        "Harrowing true tales of endurance, polar survival, and survival against impossible odds.",
    ),
}


_PLAYLIST_CACHE: Dict[str, str] = {}


def _assign_to_mood_playlist(youtube, video_id: str, mood: Optional[str]) -> Optional[str]:
    """Find or create a playlist for this story pillar and add the uploaded video."""
    title, desc = MOOD_PLAYLISTS.get(mood or "mystery", MOOD_PLAYLISTS["mystery"])
    playlist_id = _PLAYLIST_CACHE.get(title)
    if not playlist_id:
        existing = youtube.playlists().list(part="snippet", mine=True, maxResults=25).execute()
        for pl in existing.get("items", []):
            pl_title = pl.get("snippet", {}).get("title")
            if pl_title:
                _PLAYLIST_CACHE[pl_title] = pl["id"]
        playlist_id = _PLAYLIST_CACHE.get(title)
    if not playlist_id:
        created = youtube.playlists().insert(
            part="snippet,status",
            body={
                "snippet": {"title": title, "description": desc},
                "status": {"privacyStatus": "public"},
            },
        ).execute()
        playlist_id = created["id"]
        _PLAYLIST_CACHE[title] = playlist_id
    youtube.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()
    return playlist_id


def upload_video_package(
    profile_name: str,
    metadata: Dict[str, Any],
    credentials_root: Path = Path("credentials"),
    privacy_status: str = "private",
    publish_at_iso: Optional[str] = None,
    category_id: str = "27",
    default_language: str = "en",
    made_for_kids: bool = False,
    upload_captions: bool = False,
    auto_playlist: bool = True,
    description_footer: str = "",
) -> Dict[str, Any]:
    """Upload MP4 video, thumbnail, and SRT captions to the linked YouTube channel."""
    creds = load_credentials(profile_name, credentials_root)
    youtube = build("youtube", "v3", credentials=creds)

    video_file = Path(metadata["video_file"])
    thumb_file = Path(metadata["thumbnail_file"]) if metadata.get("thumbnail_file") else None
    srt_file = Path(metadata["subtitles_file"]) if metadata.get("subtitles_file") else None

    if not video_file.exists():
        raise FileNotFoundError(f"Video file not found: {video_file}")

    title = str(metadata["title"])[:100]
    description = (str(metadata.get("description", "")) + description_footer).strip()[:4950]
    tags = [str(t)[:30] for t in metadata.get("tags", [])][:20]

    # YouTube requires privacyStatus="private" when publishAt is set
    effective_privacy = "private" if publish_at_iso else privacy_status
    status_body: Dict[str, Any] = {
        "privacyStatus": effective_privacy,
        "selfDeclaredMadeForKids": made_for_kids,
        "embeddable": True,
        "publicStatsViewable": True,
    }
    if publish_at_iso:
        status_body["publishAt"] = publish_at_iso

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": category_id,
            "defaultLanguage": default_language,
            "defaultAudioLanguage": default_language,
        },
        "status": status_body,
    }

    media = MediaFileUpload(str(video_file), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    retries = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                print(f"      Upload progress: {int(status.progress() * 100)}%")
        except HttpError as err:
            if err.resp.status in (500, 502, 503, 504) and retries < 4:
                retries += 1
                time.sleep(2 ** retries)
                continue
            if publish_at_iso and err.resp.status in (400, 403):
                print(f"      Scheduled publishAt rejected ({err.resp.status}); retrying as private draft...")
                publish_at_iso = None
                effective_privacy = "private"
                body["status"] = {"privacyStatus": "private", "selfDeclaredMadeForKids": made_for_kids}
                media = MediaFileUpload(str(video_file), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
                request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
                response = None
                continue
            raise

    video_id = response["id"]
    print(f"      Uploaded video ID: {video_id}")

    # Set custom thumbnail
    if thumb_file and thumb_file.exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumb_file), mimetype="image/png"),
            ).execute()
            print("      Custom thumbnail attached.")
        except HttpError as err:
            print(f"      Warning: Thumbnail upload skipped ({err.resp.status}): {err}")

    # Upload SRT captions track
    if upload_captions and srt_file and srt_file.exists():
        try:
            youtube.captions().insert(
                part="snippet",
                body={
                    "snippet": {
                        "videoId": video_id,
                        "language": default_language,
                        "name": "English",
                        "isDraft": False,
                    }
                },
                media_body=MediaFileUpload(str(srt_file), mimetype="application/octet-stream"),
            ).execute()
            print("      Subtitles (.srt) uploaded.")
        except HttpError as err:
            print(f"      Warning: Caption upload skipped ({err.resp.status}): {err}")

    playlist_id = None
    if auto_playlist:
        try:
            playlist_id = _assign_to_mood_playlist(youtube, video_id, metadata.get("mood"))
            print(f"      Added to playlist: {playlist_id}")
        except HttpError as err:
            print(f"      Warning: Playlist assignment skipped ({err.resp.status}): {err}")

    return {
        "video_id": video_id,
        "watch_url": f"https://www.youtube.com/watch?v={video_id}",
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "privacy_status": effective_privacy,
        "publish_at": publish_at_iso,
        "playlist_id": playlist_id,
    }


def post_engagement_comment(
    youtube,
    video_id: str,
    comment_text: str,
) -> bool:
    """Post an engagement discussion comment on a public video (youtube.force-ssl scope)."""
    text = comment_text.strip()
    if not text:
        return False
    try:
        youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "snippet": {
                            "textOriginal": text[:2000],
                        }
                    },
                }
            },
        ).execute()
        return True
    except HttpError as err:
        print(f"   Comment post skipped for {video_id} ({err.resp.status})")
        return False
