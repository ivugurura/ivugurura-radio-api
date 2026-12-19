from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from typing import Optional

from apps.medias.models import Track
from apps.medias.services.assets import processed_mp3_path
from apps.studio.models import Studio

# Same song re-encoded or re-tagged rarely drifts more than this in length.
DURATION_TOLERANCE_SECONDS = Decimal("2")
# Window for the size check. Copies of one recording transcoded to the studio
# bitrate differ by encoder padding only (a few tens of milliseconds).
TIGHT_DURATION_SECONDS = Decimal("0.15")
# Encoded audio sizes (ID3 tag and cover art excluded) within this ratio.
AUDIO_SIZE_TOLERANCE = 0.002
# Upper bound on rows compared in Python; the duration window keeps it small.
MAX_CANDIDATES = 20


def find_exact_duplicate(studio: Studio, content_hash: str) -> Optional[Track]:
    """Live track in this studio whose file has the same SHA-256 (level 1)."""
    return Track.objects.filter(studio=studio, content_hash=content_hash).first()


def audio_bytes(path: Optional[Path]) -> Optional[int]:
    """
    Size of an MP3 without its leading ID3v2 tag: tags and cover art vary
    between copies of one song, the audio frames do not. Reads 10 bytes.
    """
    if path is None:
        return None
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            size = os.fstat(f.fileno()).st_size
    except OSError:
        return None
    if len(head) == 10 and head[:3] == b"ID3":
        tag = (
            (head[6] & 0x7F) << 21
            | (head[7] & 0x7F) << 14
            | (head[8] & 0x7F) << 7
            | (head[9] & 0x7F)
        )
        footer = 10 if head[5] & 0x10 else 0
        size -= 10 + tag + footer
    return max(size, 0)


def _sizes_match(a: Optional[int], b: Optional[int]) -> bool:
    if not a or not b:
        return False
    return abs(a - b) <= AUDIO_SIZE_TOLERANCE * max(a, b)


def _same_tags(track: Track, other: Track) -> bool:
    title = (track.title or "").strip().lower()
    artist = (track.artist or "").strip().lower()
    return bool(
        title
        and artist
        and title == (other.title or "").strip().lower()
        and artist == (other.artist or "").strip().lower()
    )


def find_similar_duplicate(
    track: Track, duration: float, encoded_audio_bytes: Optional[int]
) -> Optional[Track]:
    """
    Earliest track in the studio that is probably the same song (level 2).
    One query fetches tracks within DURATION_TOLERANCE_SECONDS; a track matches
    when either
      - title and artist are equal (case-insensitive), or
      - its length is within TIGHT_DURATION_SECONDS and its encoded audio size
        is within AUDIO_SIZE_TOLERANCE (catches untagged / renamed copies).
    Only tracks inside the tight window have their file opened (10 bytes).
    This only flags: staff decide what to keep.
    """
    if not duration:
        return None
    length = Decimal(str(duration))
    candidates = (
        Track.objects.filter(
            studio_id=track.studio_id,
            duration_seconds__gte=length - DURATION_TOLERANCE_SECONDS,
            duration_seconds__lte=length + DURATION_TOLERANCE_SECONDS,
        )
        .exclude(id=track.id)
        .exclude(state__in=[Track.State.FAILED, Track.State.UPLOADING])
        .select_related("studio")
        .order_by("created_at")[:MAX_CANDIDATES]
    )
    for other in candidates:
        if _same_tags(track, other):
            return other
        if abs(other.duration_seconds - length) > TIGHT_DURATION_SECONDS:
            continue
        if _sizes_match(encoded_audio_bytes, audio_bytes(processed_mp3_path(other))):
            return other
    return None
