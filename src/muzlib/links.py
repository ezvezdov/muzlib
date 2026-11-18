"""
Parses YouTube Music / YouTube links into what they point to: a song, an album or an artist.

Only the link itself is inspected here; `Muzlib.resolve_link` looks the result up on
YouTube Music. Recognised forms:

    Song    music.youtube.com/watch?v=ID   youtube.com/watch?v=ID   youtu.be/ID
    Album   music.youtube.com/browse/MPREb_…   music.youtube.com/playlist?list=OLAK5uy_…
    Artist  music.youtube.com/channel/UC…   music.youtube.com/browse/UC…   youtube.com/channel/UC…

Playlists are recognised but raise `UnsupportedLinkError`; anything else raises `LinkError`.
"""

import re
from dataclasses import dataclass
from enum import Enum
from urllib.parse import parse_qs, urlparse

from .errors import LinkError, UnsupportedLinkError

YOUTUBE_HOSTS = {"music.youtube.com", "youtube.com", "www.youtube.com", "m.youtube.com"}
SHORT_HOSTS = {"youtu.be", "www.youtu.be"}

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")
# Albums are also published as playlists whose IDs start with OLAK5uy_
ALBUM_PLAYLIST_PREFIX = "OLAK5uy_"
ALBUM_BROWSE_PREFIX = "MPREb_"


class LinkType(str, Enum):
    """What a link points to."""
    SONG = "song"
    ALBUM = "album"
    ARTIST = "artist"


@dataclass(frozen=True)
class ParsedLink:
    """
    A recognised link.

    Attributes:
        type (LinkType): What the link points to.
        id (str): A video ID for songs, an album browse ID (MPREb_…) or album playlist
            ID (OLAK5uy_…) for albums, a channel ID (UC…) for artists.
    """
    type: LinkType
    id: str


def parse_link(link: str) -> ParsedLink:
    """
    Works out what a YouTube Music or YouTube link points to.

    Args:
        link (str): The link, with or without "https://".

    Returns:
        ParsedLink: The type and ID of what the link points to.

    Raises:
        UnsupportedLinkError: The link points to a playlist.
        LinkError: The link isn't a YouTube Music / YouTube link to a song, album or artist.
    """
    text = link.strip()
    if not text:
        raise LinkError("The link is empty.")
    url = urlparse(text if "://" in text else "https://" + text)
    if url.scheme not in ("http", "https"):
        raise LinkError(f"Not a web link: {link}")
    host = (url.hostname or "").lower()
    path = url.path.rstrip("/")
    query = parse_qs(url.query)

    if host in SHORT_HOSTS:
        video_id = path.lstrip("/")
        if _VIDEO_ID.fullmatch(video_id):
            return ParsedLink(LinkType.SONG, video_id)
        raise LinkError(f"Not a link to a song: {link}")

    if host not in YOUTUBE_HOSTS:
        raise LinkError(f"Not a YouTube Music link: {link}")

    if path == "/watch":
        video_id = query.get("v", [""])[0]
        if _VIDEO_ID.fullmatch(video_id):
            # A song played from an album or playlist (&list=…) is still that song
            return ParsedLink(LinkType.SONG, video_id)
        if query.get("list"):
            return _playlist(query["list"][0], link)
        raise LinkError(f"The link has no song ID: {link}")

    if path == "/playlist":
        return _playlist(query.get("list", [""])[0], link)

    match = re.fullmatch(r"/(channel|browse)/([A-Za-z0-9_-]+)", path)
    if match:
        kind, browse_id = match.groups()
        if browse_id.startswith("MPLA"):  # an artist page ID: MPLA + channel ID
            browse_id = browse_id[len("MPLA"):]
        if _CHANNEL_ID.fullmatch(browse_id):
            return ParsedLink(LinkType.ARTIST, browse_id)
        if kind == "browse" and browse_id.startswith(ALBUM_BROWSE_PREFIX):
            return ParsedLink(LinkType.ALBUM, browse_id)
        if kind == "browse" and browse_id.startswith("VL"):
            return _playlist(browse_id[len("VL"):], link)

    raise LinkError(f"Not a link to a song, album or artist: {link}")


def _playlist(playlist_id: str, link: str) -> ParsedLink:
    if playlist_id.startswith(ALBUM_PLAYLIST_PREFIX):
        return ParsedLink(LinkType.ALBUM, playlist_id)
    if playlist_id:
        raise UnsupportedLinkError(f"Playlists aren't supported yet: {link}")
    raise LinkError(f"The link has no playlist ID: {link}")
