"""Free vidIQ-style YouTube SEO engine: live YouTube Autocomplete, competitor check, and 0-100 scorecard."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from typing import List, Tuple

import requests


IRRELEVANT_AUTOCOMPLETE_TERMS = (
    "class 5",
    "class 6",
    "class 7",
    "class 8",
    "class 9",
    "class 10",
    "question answer",
    "questions and answers",
    "ncert",
    "pdf",
    "mcq",
    "worksheet",
    "homework",
    "hindi",
    "tamil",
    "telugu",
    "malayalam",
    "movie",
    "film",
    "trailer",
    "full movie",
    "interview",
    "dhruv rathee",
    "reaction",
    "podcast",
    "song",
    "music video",
    "lyrics",
    "game",
    "gameplay",
    "netflix",
    "season",
    "episode",
    "book",
    "summary",
    "rising",
    "anime",
    "roblox",
    "minecraft",
)


@dataclass
class KeywordResearch:
    primary_keyword: str
    autocomplete_keywords: List[str]
    competitor_titles: List[str]


def fetch_youtube_autocomplete(seed_query: str, max_results: int = 12) -> List[str]:
    """Query YouTube's live search autocomplete API for real viewer search phrases."""
    clean_seed = re.sub(r"[^\w\s'-]", " ", seed_query).strip()
    words = clean_seed.split()
    queries = [" ".join(words[:3])]
    if len(words) >= 2:
        queries.append(f"{words[0]} {words[1]} documentary")
        queries.append(f"{words[0]} {words[1]} mystery")

    collected: List[str] = []
    seen = set()
    for q in dict.fromkeys(queries):
        try:
            resp = requests.get(
                "https://suggestqueries.google.com/complete/search",
                params={"client": "firefox", "ds": "yt", "q": q},
                timeout=8,
            )
            resp.raise_for_status()
            suggestions = resp.json()[1]
        except Exception:
            continue
        for item in suggestions:
            s = str(item).strip()
            sl = s.lower()
            if not s or sl in seen:
                continue
            if any(bad in sl for bad in IRRELEVANT_AUTOCOMPLETE_TERMS):
                continue
            seen.add(sl)
            collected.append(s)
            if len(collected) >= max_results:
                return collected
    return collected


def fetch_competitor_titles(query: str, limit: int = 6) -> List[str]:
    """Sample top YouTube search titles via yt-dlp to benchmark winning phrasing."""
    try:
        proc = subprocess.run(
            [
                "python",
                "-m",
                "yt_dlp",
                "--flat-playlist",
                "--dump-single-json",
                f"ytsearch{limit}:{query}",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return []
        data = json.loads(proc.stdout)
        titles: List[str] = []
        for entry in data.get("entries", []):
            t = (entry.get("title") or "").strip()
            views = entry.get("view_count")
            if t:
                label = f"{t} ({views:,} views)" if isinstance(views, int) else t
                titles.append(label)
        return titles[:limit]
    except Exception:
        return []


def research_topic_seo(topic: str) -> KeywordResearch:
    """Gather live YouTube Autocomplete suggestions and top competitor titles for a topic."""
    # Extract core subject words (before colon or first 4 meaningful words)
    head = topic.split(":")[0].strip()
    core_words = [w for w in re.findall(r"[A-Za-z0-9']+", head) if w.lower() not in {"the", "a", "an", "of"}]
    seed = " ".join(core_words[:3]) or head[:40]
    suggestions = fetch_youtube_autocomplete(seed)
    primary = suggestions[0] if suggestions else seed.lower()
    competitors = fetch_competitor_titles(seed, limit=5)
    return KeywordResearch(
        primary_keyword=primary,
        autocomplete_keywords=suggestions,
        competitor_titles=competitors,
    )


def optimize_and_score_metadata(
    title: str,
    description: str,
    tags: List[str],
    research: KeywordResearch,
    engagement_question: str = "",
) -> Tuple[str, str, List[str], int, List[str]]:
    """Apply vidIQ-style on-page YouTube SEO checklist and return (title, desc, tags, score, notes)."""
    notes: List[str] = []
    score = 0

    clean_title = title.strip()[:70]
    kw_tokens = [t for t in research.primary_keyword.lower().split() if len(t) > 2]
    title_l = clean_title.lower()
    if kw_tokens and all(tok in title_l for tok in kw_tokens[:2]):
        score += 25
    else:
        notes.append(f"Title missing core keyword '{research.primary_keyword}'")

    if 35 <= len(clean_title) <= 65:
        score += 15
    else:
        notes.append(f"Title length {len(clean_title)} outside ideal 35-65 chars")

    # Build optimized tag list under YouTube's 500-char limit
    merged_tags: List[str] = []
    seen_t = set()
    for candidate in [*research.autocomplete_keywords, *tags]:
        t = re.sub(r"[^\w\s'-]", "", str(candidate)).strip()
        if len(t) > 30:
            t = t[:30].rsplit(" ", 1)[0].strip()
        tl = t.lower()
        if t and tl not in seen_t:
            seen_t.add(tl)
            merged_tags.append(t)

    # Trim tags so total length <= 460 chars
    final_tags: List[str] = []
    total_chars = 0
    for t in merged_tags:
        if total_chars + len(t) + 1 > 460 or len(final_tags) >= 20:
            break
        final_tags.append(t)
        total_chars += len(t) + 1

    if len(final_tags) >= 10:
        score += 20
    else:
        notes.append("Fewer than 10 tags")

    # Preserve gripping narrative hook at top of description; add missing SEO phrases cleanly below
    top_kws = [k for k in research.autocomplete_keywords[:3] if k.lower() not in description.lower()]
    desc_parts = [description.strip()]
    if engagement_question:
        desc_parts.append(f"\nWhat do you think really happened? {engagement_question.strip()}")
    if top_kws:
        desc_parts.append(f"\nTopics covered: {', '.join(top_kws[:3])}.")

    hashtags = []
    for t in final_tags[:4]:
        ht = "#" + re.sub(r"[^A-Za-z0-9]", "", t.title())
        if len(ht) > 2 and ht not in hashtags:
            hashtags.append(ht)
    if hashtags:
        desc_parts.append("\n" + " ".join(hashtags))

    final_desc = "\n".join(desc_parts).strip()
    if len(final_desc) >= 250:
        score += 20
    if "chapters:" in final_desc.lower():
        score += 10
    if hashtags:
        score += 10

    return clean_title, final_desc, final_tags, min(100, score), notes


def ensure_short_entity_title(raw_title: str, research: KeywordResearch) -> str:
    """Ensure a Short title keeps its core searchable entity name and hits 35-58 chars pre-#Shorts."""
    short_base = raw_title.replace("#Shorts", "").replace("#shorts", "").strip().rstrip(" -:|")
    kw_tokens = [tok for tok in research.primary_keyword.lower().split() if len(tok) > 2]
    if kw_tokens and not all(tok in short_base.lower() for tok in kw_tokens[:2]):
        subject_prefix = research.primary_keyword.title()
        short_base = f"{subject_prefix}: {short_base}" if short_base else subject_prefix
    if len(short_base) < 35:
        short_base = f"{short_base} Mystery Explained"
    if len(short_base) > 56:
        short_base = short_base[:56].rsplit(" ", 1)[0]
    return short_base.rstrip(" -:|")
