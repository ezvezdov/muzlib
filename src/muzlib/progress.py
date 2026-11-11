"""Progress events reported by the Muzlib core while a track is processed."""

from dataclasses import dataclass
from enum import Enum


class Stage(str, Enum):
    """The step a track is currently in."""
    DOWNLOADING = "downloading"
    CONVERTING = "converting"
    TAGGING = "tagging"
    DONE = "done"


@dataclass(frozen=True)
class DownloadProgress:
    """
    A progress update for one track.

    Attributes:
        track_id (str): The YouTube Music ID of the track.
        stage (Stage): The step the track is in.
        downloaded_bytes (int or None): Bytes downloaded so far (DOWNLOADING only).
        total_bytes (int or None): Expected size in bytes, if known (DOWNLOADING only).
    """
    track_id: str
    stage: Stage
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
