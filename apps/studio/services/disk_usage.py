"""Disk figures for a studio, read from the filesystem."""

import os
import shutil
from pathlib import Path

from django.conf import settings

from apps.studio.models import Studio


def _folder_bytes(folder: Path) -> int:
    """Total size of the files under ``folder``; 0 when it doesn't exist."""
    total = 0
    # os.walk skips unreadable or missing folders and doesn't follow symlinks.
    for dirpath, _dirnames, filenames in os.walk(folder):
        for name in filenames:
            try:
                total += os.lstat(os.path.join(dirpath, name)).st_size
            except FileNotFoundError:
                # The upload pipeline moves and deletes files while we walk.
                continue
    return total


def _free_bytes(path: Path) -> int:
    """Free space on the disk holding ``path``, which may not exist yet."""
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def studio_disk_usage(studio: Studio) -> tuple[int, int]:
    """Return (used_bytes, total_bytes) for ``studio``.

    The total is what the studio could grow to: the disk's free space plus what
    the studio already uses. Free space is shared, so studios' totals differ by
    their own usage and must not be added together.
    """
    root = Path(settings.RADIO_STUDIOS_ROOT)
    used = _folder_bytes(root / studio.slug)
    return used, used + _free_bytes(root)
