"""
Muzlib Downloader: A robust CLI utility for downloading and tagging music from YouTube Music.

This module provides a complete pipeline for searching, downloading, and managing 
a local music library. It leverages `ytmusicapi` to fetch accurate metadata and 
lyrics, `yt-dlp` to handle high-quality audio extraction, and `mutagen` to embed 
rich ID3 or Vorbis tags (including cover art) directly into the downloaded files.

Key Features:
    * Download scopes: Individual songs, full albums, or complete artist discographies.
    * Automatic metadata tagging, including synchronized lyrics and album art.
    * Smart file structuring (Artist/Album/Track) and duplicate detection.
    * Library state management (tracking downloaded files and handling backups).
    * Interactive CLI (via `rich` and `questionary`) and non-interactive automation modes.
"""

import os
import re
import json
import time
import shutil
import base64
from enum import Enum

import requests
import yt_dlp
from ytmusicapi import YTMusic

from . import lyrics_utils
from .tag_utils import tag_utils
from . import logging_utils
from . import files_utils
from . import text_utils
from . import links
from .errors import DownloadError, LibraryError, LinkError
from .progress import DownloadProgress, Stage


def _get_image(url:str, retries=3, delay=1) -> str:
    """
    Downloads an image from a URL and encodes it as a base64 string.

    This function attempts to fetch an image from the provided URL. If the 
    request fails (e.g., a non-200 HTTP status code), it will retry a specified 
    number of times with a delay between each attempt to handle temporary 
    network issues.

    Args:
        url (str): The direct URL to the image resource.
        retries (int, optional): The maximum number of attempted downloads. 
            Defaults to 3.
        delay (int, optional): The wait time in seconds between retry attempts. 
            Defaults to 1.

    Returns:
        str or dict: A base64-encoded string representation of the image if 
            successful. If all retries fail, it returns an empty dictionary `{}`.
    """
    for _ in range(retries):
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            return base64.b64encode(response.content).decode('utf-8')

        time.sleep(delay)

    logging_utils.logger.warning(f"Failed to download image. Status code: {response.status_code}")
    return ''


def _join_query(artist_name: str, title: str) -> str:
    """Joins the non-empty search terms, so a free-text search has no dangling separator."""
    return " – ".join(part for part in (artist_name, title) if part)


# How often a track is tried again when YouTube refuses its stream (HTTP 403), and the pause between
_FORBIDDEN_RETRIES = 2
_FORBIDDEN_RETRY_DELAY = 1

# The cookies file shipped with muzlib (a throwaway account), for Muzlib(cookie_file=...)
BUNDLED_COOKIE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'cookies.txt')


def _strip_video_suffix(title: str) -> str:
    """Removes "(Official Video)", "[Official Audio]", "(Lyric Video)" and the like from a title."""
    return re.sub(r"\s*[(\[](?:official\s+)?(?:music\s+|lyrics?\s+)?(?:video|audio|visuali[sz]er)[)\]]",
                  "", title, flags=re.I)


def _same_song(a: dict, b: dict) -> bool:
    """True if two search results have the same cleaned-up title and share an artist."""
    def title(result):
        return text_utils.trackname_remove_unnecessary(_strip_video_suffix(result.get('title', ''))).strip().lower()
    def artists(result):
        return {artist['name'].strip().lower() for artist in result.get('artists') or [] if artist.get('name')}
    return title(a) == title(b) and bool(artists(a) & artists(b))


def _init_track_info():
    """
    Initializes and returns a standardized dictionary for storing track metadata.

    This function creates a template dictionary to ensure consistent key structure 
    across the application. All fields are initialized with default empty values 
    (empty strings for text fields and empty lists for artist collections) before 
    being populated with actual data.

    Returns:
        dict: A dictionary template containing the following keys:
            - ytm_id (str): YouTube Music ID.
            - ytm_title (str): YouTube Music title.
            - track_name (str): The song's title.
            - track_artists (list): A list of track artists.
            - track_artists_str (str): Artists joined into a single string.
            - release_date (str): The release date or year.
            - album_name (str): The album's title.
            - album_artists (list): A list of album artists.
            - track_number (str): The track's number on the album.
            - total_tracks (str): Total tracks on the album.
            - lyrics (str): The track's lyrics.
            - cover (str): Album cover art data (typically base64).
    """
    track_info = {}
    track_info['ytm_id'] = ""
    track_info['ytm_title'] = ""
    track_info['track_name'] = ""
    track_info['track_artists'] = []
    track_info['track_artists_str'] = ""
    track_info['release_date'] = ""
    track_info['album_name'] = ""
    track_info['album_artists'] = []
    track_info['track_number'] = ""
    track_info['total_tracks'] = ""
    track_info['lyrics'] = ""
    track_info['cover'] = ""
    return track_info

class SearchType(str, Enum):
    """
    Enumeration defining the permitted search scopes for the music library.

    By inheriting from both `str` and `Enum`, these attributes behave as standard 
    strings. This allows for direct string comparison and seamless JSON serialization 
    while maintaining the strict type safety of an Enum. The values map directly to 
    the filter parameters expected by the underlying music API.

    Attributes:
        ARTIST (str): Represents a search scoped to musical artists. Value: "artists".
        ALBUM (str): Represents a search scoped to music albums. Value: "albums".
        SONG (str): Represents a search scoped to individual songs or tracks. Value: "songs".
        
    Examples:
        >>> SearchType.ARTIST == "artists"
        True
        >>> print(f"Searching for {SearchType.ALBUM}...")
        'Searching for albums...'
    """
    ARTIST = "artists"
    ALBUM = "albums"
    SONG = "songs"

class Muzlib():
    """
    Initializes the Muzlib downloader instance.

    Sets up the YouTube downloader options, database paths, and temporary 
    directories required for downloading and tagging music.

    Args:
        library_path (str): The root directory where downloaded music will be stored.
        audio_format (str, optional): The preferred audio format (e.g. "opus", "m4a", "mp3"). Defaults to "opus".
        skip_downloaded (bool, optional): If True, skips downloading tracks already present in the local database. Defaults to False.
        cookie_file (str, optional): Netscape-format cookies file passed to yt-dlp, which also
            saves updated cookies back to it. Pass `BUNDLED_COOKIE_FILE` for the cookies shipped
            with muzlib. Defaults to None (no cookies): with cookies, yt-dlp switches to YouTube
            clients that currently fail every download.
        ydl_options (dict, optional): Extra yt-dlp options that override muzlib's defaults,
            e.g. `{"js_runtimes": {"quickjs": {"path": "/path/to/qjs"}}}`. Defaults to None.
        progress_hook (callable, optional): Called with a `DownloadProgress` event while each
            track is downloaded, converted and tagged. Called from the downloading thread.
            Defaults to None.

    Raises:
        LibraryError: If the library directory or its metadata files can't be created or read.
    """
    def __init__(self, library_path: str, audio_format="opus", skip_downloaded=False, *,
                 cookie_file: str | None = None, ydl_options: dict | None = None,
                 progress_hook=None):


        self.extension = "." + audio_format.lower()
        self.progress_hook = progress_hook
        self._converting_track_id = None

        self.ydl_opts = {
            'format': 'bestaudio',
            'outtmpl': '%(id)s.%(ext)s',
            'retries': 5,  # Retry 5 times for errors
            'noprogress': True,
            'quiet': True,
            'no_warnings': True,
            'progress_hooks': [self._on_ydl_progress],
            'postprocessor_hooks': [self._on_ydl_postprocessor],
        }

        if audio_format == 'opus':
            # Prefer native opus
            self.ydl_opts['format'] = 'bestaudio[acodec=opus]/bestaudio'
            self.ydl_opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'opus',   # stream copy if already opus
            }]

        elif audio_format == 'm4a':
            # Prefer native AAC in m4a
            self.ydl_opts['format'] = 'bestaudio[ext=m4a]/bestaudio'
            self.ydl_opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'm4a',    # stream copy if already m4a
            }]

        elif audio_format == 'mp3':
            self.ydl_opts['format'] = 'bestaudio[acodec=opus]/bestaudio'
            self.ydl_opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '0',   # or '320'
            }]

        if cookie_file is not None:
            self.ydl_opts['cookiefile'] = cookie_file
        self.ydl_opts.update(ydl_options or {})

        self.use_db = skip_downloaded

        self.info_path = '.muzlib'
        self.tmp_path = files_utils.get_tmp_folder()

        self.library_path = library_path
        self.db_path = "db.json"
        self.artists_rename_path = "artists_rename.json"
        self._backup_path_prefix = "muzlib_backup_"
        self.missing_path = "missing.json"

        try:
            self._init_library()
            self.db = {}
            self.__load_db()
        except (OSError, ValueError) as e:
            raise LibraryError(f"Could not open library at {library_path}: {e}") from e

        self.ytmusic = YTMusic()
        self.ydl = yt_dlp.YoutubeDL(self.ydl_opts)



    def _init_library(self):
        """
        Initializes the library directory structure and required metadata files.

        Creates the main library folder and the `.muzlib` hidden folder. It also 
        initializes the tracking database and the artist renaming JSON files if 
        they do not already exist.
        """

        # Ensure the path ends with a slash (optional)
        self.library_path = os.path.join(self.library_path, '')

        # Create the directory
        os.makedirs(self.library_path, exist_ok=True)
        logging_utils.logger.debug(f"Folders created successfully at: {self.library_path}")

        self.ydl_opts['outtmpl'] = os.path.join(self.tmp_path, self.ydl_opts['outtmpl'])

        # Database path
        self.info_path = os.path.join(self.library_path, self.info_path)
        os.makedirs(self.info_path, exist_ok=True)
        self.db_path = os.path.join(self.info_path, self.db_path)

        # Artists_rename
        self.artists_rename_path = os.path.join(self.info_path, self.artists_rename_path)
        if not os.path.exists(self.artists_rename_path):
            with open(self.artists_rename_path, "w", encoding="utf-8") as file:
                json.dump({}, file, indent=4, ensure_ascii=False)
            self.artists_rename = {}
        else:
            with open(self.artists_rename_path, "r", encoding="utf-8") as file:
                self.artists_rename = json.load(file)


    def _artist_rename(self, artist_name: str) -> str:
        """
        Renames an artist based on the custom mapping in `.muzlib/artists_rename.json`.

        Args:
            artist_name (str): The original artist name fetched from YouTube Music.

        Returns:
            str: The mapped custom artist name if it exists, otherwise the original name.
        """
        return self.artists_rename.get(artist_name, artist_name)

    def _find_audio_counterpart(self, track: dict, ytm_album_id: str) -> str | None:
        """
        Finds the audio-only ("Art Track") version of an album track that is a music video.

        First checks the counterpart provided by the watch playlist, then falls back to
        searching songs with the same title and artist. Results from the same album are
        preferred, otherwise the one with the closest duration is chosen.

        Args:
            track (dict): The album track dictionary returned by `ytmusic.get_album`.
            ytm_album_id (str): The YouTube Music album browse ID the track belongs to.

        Returns:
            str or None: The video ID of the audio track, or None if no match was found.
        """
        video_id = track['videoId']

        try:
            watch_tracks = self.ytmusic.get_watch_playlist(video_id, limit=1)['tracks']
            counterpart = watch_tracks[0].get('counterpart') if watch_tracks else None
            if counterpart and counterpart.get('videoType') == 'MUSIC_VIDEO_TYPE_ATV':
                return counterpart['videoId']
        except Exception as e:
            logging_utils.logger.debug(f"Failed to fetch watch playlist for {video_id}: {e}")

        title = text_utils.trackname_remove_unnecessary(track['title']).lower()
        artists = {artist['name'].strip().lower() for artist in track['artists']}

        try:
            results = self.ytmusic.search(f"{', '.join(artists)} {title}", filter="songs", limit=10)
        except Exception as e:
            logging_utils.logger.warning(f"Failed to search audio track for {video_id}: {e}")
            return None

        candidates = [
            song for song in results
            if song.get('videoId')
            and song.get('videoType') == 'MUSIC_VIDEO_TYPE_ATV'
            and text_utils.trackname_remove_unnecessary(song['title']).lower() == title
            and artists & {artist['name'].strip().lower() for artist in song.get('artists', [])}
        ]
        if not candidates:
            logging_utils.logger.warning(f"No audio track found for music video {video_id} ({track['title']}), downloading video audio")
            return None

        duration = track.get('duration_seconds') or 0
        best = min(candidates, key=lambda song: (
            (song.get('album') or {}).get('id') != ytm_album_id,
            abs((song.get('duration_seconds') or 0) - duration),
        ))
        logging_utils.logger.info(f"Replaced music video {video_id} with audio track {best['videoId']} ({track['title']})")
        return best['videoId']

    def _get_album_metadata(self, ytm_album_id: str, single_id: str = None, single_name: str = None) -> dict:
        """
        Generator that yields detailed metadata for each track in an album or single.

        Args:
            ytm_album_id (str): The YouTube Music album browse ID.
            single_id (str, optional): The specific video ID if downloading a single track. Defaults to None.
            single_name (str, optional): The name of the single track. Defaults to None.

        Yields:
            dict: A `track_info` dictionary populated with the metadata for the current track.
        """

        album_details = self.ytmusic.get_album(ytm_album_id)
        # A single track is found by its video ID; by title only if the ID isn't on the album
        # (titles alone can match several tracks, e.g. "Intro" and "Intro (Reprise)")
        single_id_on_album = single_id is not None and any(
            track.get('videoId') == single_id for track in album_details['tracks'])
        for track in album_details['tracks']:
            track_info = _init_track_info()
            track_info['ytm_id'] = track['videoId']
            track_info['track_name'] = text_utils.trackname_remove_unnecessary(track['title'])

            # Single downloading
            if not single_name is None and not single_id is None and len(album_details['tracks']) > 1:
                if single_id_on_album:
                    if track_info['ytm_id'] != single_id:
                        continue
                elif not track['title'] in single_name:
                    continue
            # Albums sometimes contain music video clips instead of audio tracks
            if track.get('videoType') != 'MUSIC_VIDEO_TYPE_ATV':
                track_info['ytm_id'] = self._find_audio_counterpart(track, ytm_album_id) or track_info['ytm_id']

            song_artists = [artist['name'].strip() for artist in track['artists']] + text_utils.get_feat_artists(track['title'])
            track_info['track_artists'] = [self._artist_rename(artist) for artist in song_artists]
            track_info['track_artists_str'] = ", ".join(track_info['track_artists'])
            track_info['release_date'] = album_details['year'] if 'year' in album_details else ''

            # TODO: Set album and track number in singles too
            if album_details['trackCount'] > 1:
                track_info['album_name'] = text_utils.trackname_remove_unnecessary(album_details['title'])
                track_info['track_number'] = track['trackNumber']
                track_info['total_tracks'] = album_details['trackCount']

            album_artists = [artist['name'].strip() for artist in album_details['artists']] + text_utils.get_feat_artists(track_info['album_name'])
            track_info['album_artists'] = [self._artist_rename(artist) for artist in album_artists]
            track_info['lyrics'] = lyrics_utils.get_lyrics(track_info['track_name'], track_info['track_artists_str'], ytmusic=self.ytmusic, video_id=track_info['ytm_id'])
            track_info['cover'] = _get_image(album_details['thumbnails'][-1]['url'])
            track_info['ytm_title'] = f"{track_info['track_artists_str']} - {track['title']}"

            yield track_info

    def search(self, search_type: SearchType, *, artist_name: str = "", album_name: str = "", song_name: str = "") -> list[dict]:
        """
        Queries YouTube Music for artists, albums, or specific songs.

        Args:
            search_type (SearchType): The scope of the search (ARTIST, ALBUM, or SONG).
            artist_name (str, optional): The target artist's name. Defaults to "".
            album_name (str, optional): The target album's name. Defaults to "".
            song_name (str, optional): The target song's title. Defaults to "".

        Returns:
            list: A list of search result dictionaries returned by the ytmusicapi.
        """
        search_query = ""
        if search_type == SearchType.ARTIST:
            search_query = artist_name
        elif search_type == SearchType.ALBUM:
            search_query = _join_query(artist_name, album_name)
        elif search_type == SearchType.SONG:
            search_query = _join_query(artist_name, song_name)

        return self.ytmusic.search(search_query, filter=search_type.value, limit=20)

    def search_all(self, query: str) -> list[tuple[SearchType, dict]]:
        """
        Searches songs, albums and artists at once, in YouTube Music's own order.

        Uses YouTube Music's unfiltered search (its "All" results), so the ranking is
        YouTube Music's: the top result first, then the rest by relevance and popularity.
        Only what muzlib can download is kept: songs, albums and artists, plus the top
        result when it's an official music video (downloaded as its album track).
        Playlists, podcasts, episodes and other videos are left out.

        Songs in these results don't say which album they're on; `get_track_info` looks
        it up when the song is downloaded.

        Args:
            query (str): Free-text search terms.

        Returns:
            list: `(search_type, result)` pairs, best first. Each result can be passed to
                `go_though_search_results`, `get_download_summary` and `get_track_info`
                with its search type, like the results of `search`.
        """
        results = []
        seen = set()
        top_artist = None
        # Songs listed under a top-result artist come without artist names
        filling_top_artist_songs = False
        for item in self.ytmusic.search(query, limit=20):
            result_type = item.get('resultType')
            is_top = item.get('category') == 'Top result'
            if (result_type == 'video' and is_top
                    and item.get('videoType') in ('MUSIC_VIDEO_TYPE_OMV', 'MUSIC_VIDEO_TYPE_ATV')):
                result_type = 'song'
            search_type = {'song': SearchType.SONG, 'album': SearchType.ALBUM,
                           'artist': SearchType.ARTIST}.get(result_type)
            if search_type is None:
                filling_top_artist_songs = False
                continue

            result = dict(item)
            artists = result.get('artists') or []
            if search_type == SearchType.ARTIST:
                # The top-result artist has its name and ID only under 'artists'
                if not result.get('browseId') and artists:
                    result['browseId'] = artists[0].get('id')
                if not result.get('artist') and artists:
                    result['artist'] = artists[0].get('name')
                key = result.get('browseId')
                filling_top_artist_songs = bool(is_top and key and result.get('artist'))
                if filling_top_artist_songs:
                    top_artist = {'name': result['artist'], 'id': key}
                if not result.get('artist'):
                    continue
            else:
                if search_type == SearchType.SONG:
                    key = result.get('videoId')
                    if not artists and filling_top_artist_songs:
                        artists = [top_artist]
                    else:
                        filling_top_artist_songs = False
                else:
                    key = result.get('browseId')
                    filling_top_artist_songs = False
                result['artists'] = artists

            if not key or key in seen:
                continue
            seen.add(key)
            results.append((search_type, result, result_type != item.get('resultType')))

        # A top-result music video is usually listed again as a song: put the song first instead
        if results and results[0][2]:
            video = results[0][1]
            same = next((i for i, (st, result, _) in enumerate(results[1:], start=1)
                         if st == SearchType.SONG and _same_song(video, result)), None)
            if same is not None:
                results[0] = results.pop(same)
        return [(search_type, result) for search_type, result, _ in results]

    def go_though_search_results(self, search_results: list[dict], search_type: SearchType) -> dict:
        """
        Formats and yields search results based on the search type.

        Updates the 'title' field of each raw API result to include relevant 
        artist information, making it clearer for display in interactive menus.

        Args:
            search_results (list): The raw search results from ytmusicapi.
            search_type (SearchType): The scope of the search performed.

        Yields:
            dict: The formatted search result.
        """
        for result in search_results:
            if search_type == SearchType.ARTIST:
                result['title'] = result['artist']
            elif search_type == SearchType.ALBUM:
                album_artists = [artist['name'] for artist in result['artists']]
                album_artists_str = ", ".join(album_artists)
                result['title'] = album_artists_str + " - " + result['title']
            elif search_type == SearchType.SONG:
                song_artists = [artist['name'] for artist in result['artists']]
                song_artists_str = ", ".join(song_artists)
                result['title'] = song_artists_str + " - " + result['title']
            else:
                raise ValueError(f"Invalid search type: {search_type}")

            yield result

    def resolve_link(self, link: str) -> tuple[SearchType, dict]:
        """
        Looks up what a YouTube Music / YouTube link points to.

        The result can be passed to `get_download_summary` and `get_track_info` like a
        selected search result; its 'title' is formatted like `go_though_search_results`.
        It also has 'name' (the plain song, album or artist name) and 'thumbnails'
        (as returned by ytmusicapi, smallest first).

        Args:
            link (str): A link to a song, an album or an artist (see `muzlib.links`).

        Returns:
            tuple: The `SearchType` (SONG, ALBUM or ARTIST) and the result dictionary.

        Raises:
            UnsupportedLinkError: The link points to a playlist.
            LinkError: The link isn't recognised, or YouTube Music has nothing at it.
        """
        parsed = links.parse_link(link)
        try:
            if parsed.type == links.LinkType.ARTIST:
                return SearchType.ARTIST, self._resolve_artist(parsed.id)
            if parsed.type == links.LinkType.ALBUM:
                return SearchType.ALBUM, self._resolve_album(parsed.id)
            return SearchType.SONG, self._resolve_song(parsed.id)
        except LinkError:
            raise
        except Exception as e:
            logging_utils.logger.warning(f"Failed to resolve link {link}: {e}")
            raise LinkError(f"Couldn't find this {parsed.type.value} on YouTube Music: {link}") from e

    def _resolve_artist(self, channel_id: str) -> dict:
        artist = self.ytmusic.get_artist(channel_id)
        return {'browseId': artist.get('channelId') or channel_id, 'artist': artist['name'], 'title': artist['name'],
                'name': artist['name'], 'thumbnails': artist.get('thumbnails') or []}

    def _resolve_album(self, album_id: str) -> dict:
        if album_id.startswith(links.ALBUM_PLAYLIST_PREFIX):
            browse_id = self.ytmusic.get_album_browse_id(album_id)
            if not browse_id:
                raise LinkError(f"Couldn't find the album for playlist {album_id}")
            album_id = browse_id
        album = self.ytmusic.get_album(album_id)
        album_artists_str = ", ".join(artist['name'] for artist in album['artists'])
        return {'browseId': album_id, 'artists': album['artists'],
                'title': f"{album_artists_str} - {album['title']}",
                'name': album['title'], 'thumbnails': album.get('thumbnails') or []}

    def _resolve_song(self, video_id: str) -> dict:
        tracks = self.ytmusic.get_watch_playlist(video_id, limit=1)['tracks']
        if not tracks:
            raise LinkError(f"Couldn't find song {video_id}")
        track = tracks[0]
        # A music video has no album; its audio-only counterpart usually does
        counterpart = track.get('counterpart')
        if not track.get('album') and counterpart and counterpart.get('album'):
            track = counterpart
        if not track.get('album'):
            # No counterpart given: search for the song the way album music videos are replaced
            audio_id = self._find_audio_counterpart({**track, 'title': _strip_video_suffix(track['title'])},
                                                    ytm_album_id=None)
            if audio_id:
                track = self.ytmusic.get_watch_playlist(audio_id, limit=1)['tracks'][0]
        if not track.get('album'):
            raise LinkError(f"This video isn't a song on YouTube Music (it has no album): {video_id}")
        artists_str = ", ".join(artist['name'] for artist in track['artists'])
        return {'videoId': track['videoId'], 'album': track['album'], 'artists': track['artists'],
                'title': f"{artists_str} - {track['title']}",
                'name': track['title'], 'thumbnails': track.get('thumbnail') or track.get('thumbnails') or []}

    def get_download_summary(self, search_result:dict, search_type: SearchType) -> int:
        """
        Calculates the total number of tracks to be downloaded based on the search scope.

        Args:
            search_result (dict): The specific search result object selected by the user.
            search_type (SearchType): The scope of the search.

        Returns:
            int: The total count of tracks included in the targeted download.
        """
        track_count = 0

        if search_type == SearchType.ARTIST:
            for album in self._artist_releases(search_result['browseId']):
                album_details = self.ytmusic.get_album(album['browseId'])
                track_count += album_details['trackCount']

        elif search_type == SearchType.ALBUM:
            album_details = self.ytmusic.get_album(search_result['browseId'])
            track_count = album_details['trackCount']
        elif search_type == SearchType.SONG:
            track_count = 1

        return track_count


    def get_track_info(self, search_result: dict, search_type: SearchType) -> dict:
        """
        Generator that routes the selected search result to the appropriate 
        metadata extraction method based on the download scope.

        Args:
            search_result (dict): The selected search result object.
            search_type (SearchType): The type of content to extract (ARTIST, ALBUM, SONG).

        Yields:
            dict: The populated `track_info` dictionary for each extracted track.
        """
        if search_type == SearchType.ARTIST:
            yield from self._get_discography_by_artist_id(search_result['browseId'])
        elif search_type == SearchType.ALBUM:
            yield from self._get_album_metadata(search_result['browseId'])
        elif search_type == SearchType.SONG:
            if not search_result.get('album'):
                # Results of search_all don't say which album a song is on
                search_result = self._resolve_song(search_result['videoId'])
            yield from self._get_album_metadata(search_result['album']['id'], single_id=search_result['videoId'], single_name=search_result['title'])
        else:
            raise ValueError(f"Invalid search type: {search_type}")

    def list_tracks(self, search_result: dict, search_type: SearchType) -> list[dict]:
        """
        Lists the songs a search result covers, without downloading them or fetching lyrics.

        Lets front-ends queue an album or an artist's discography track by track. Each
        track is a SONG result (with 'videoId', 'title', 'name', 'artists', 'album' and
        'thumbnails') that can be passed to `get_track_info` like a song search result.
        For an artist, a song released both on an album and as a single is listed once,
        from the album.

        Args:
            search_result (dict): A result of `search`, `search_all` or `resolve_link`.
            search_type (SearchType): Its type.

        Returns:
            list: The songs, in album order (albums before singles for an artist).
        """
        if search_type == SearchType.SONG:
            return [search_result]
        if search_type == SearchType.ALBUM:
            return self._album_tracks(search_result['browseId'])
        if search_type != SearchType.ARTIST:
            raise ValueError(f"Invalid search type: {search_type}")

        tracks = []
        seen_ids = set()
        seen_songs = set()
        for album in self._artist_releases(search_result['browseId']):
            for track in self._album_tracks(album['browseId']):
                song = (text_utils.trackname_remove_unnecessary(track['title']).strip().lower(),
                        frozenset(artist['name'].strip().lower() for artist in track['artists']))
                if track['videoId'] in seen_ids or song in seen_songs:
                    continue
                seen_ids.add(track['videoId'])
                seen_songs.add(song)
                tracks.append(track)
        return tracks

    def list_artist_songs(self, search_result: dict, artist_details: dict = None) -> list[dict]:
        """
        Lists an artist's songs, most popular first, as YouTube Music's "Songs" list for them.

        Each song is a SONG result (with 'videoId', 'title', 'name', 'artists', 'album' and
        'thumbnails') that can be passed to `get_track_info` like a song search result.

        Args:
            search_result (dict): An ARTIST result of `search`, `search_all` or `resolve_link`.
            artist_details (dict, optional): The artist's `ytmusic.get_artist`, if already fetched.

        Returns:
            list: The songs; just the few the artist page shows if YouTube Music has no full list.
        """
        if artist_details is None:
            artist_details = self.ytmusic.get_artist(search_result['browseId'])
        section = artist_details.get('songs') or {}
        tracks = section.get('results') or []
        if section.get('browseId'):
            tracks = self.ytmusic.get_playlist(section['browseId'], limit=None).get('tracks') or []
        songs = []
        seen = set()
        for track in tracks:
            if not track.get('videoId') or track['videoId'] in seen:
                continue  # not available, or listed twice
            seen.add(track['videoId'])
            songs.append({'videoId': track['videoId'], 'title': track.get('title', ''), 'name': track.get('title', ''),
                          'artists': track.get('artists') or [], 'album': track.get('album'),
                          'thumbnails': track.get('thumbnails') or []})
        return songs

    def list_releases(self, search_result: dict, artist_details: dict = None) -> list[dict]:
        """
        Lists an artist's releases: albums and EPs first, then singles, each newest first.

        Each release is an ALBUM result (with 'browseId', 'title', 'name', 'artists',
        'year', 'type' ("Album", "Single", "EP"...), 'thumbnails' and 'popularity') that can
        be passed to `list_tracks`, `get_download_summary` and `get_track_info` like an album
        search result. 'popularity' is the release's place in YouTube Music's "Popularity"
        order of the artist's albums, or of their singles: 0 is the most popular.

        Args:
            search_result (dict): An ARTIST result of `search`, `search_all` or `resolve_link`.
            artist_details (dict, optional): The artist's `ytmusic.get_artist`, if already fetched.

        Returns:
            list: The artist's releases.
        """
        if artist_details is None:
            artist_details = self.ytmusic.get_artist(search_result['browseId'])
        artist = [{'name': artist_details.get('name', ''), 'id': search_result['browseId']}]
        releases = []
        for release in self._artist_releases(search_result['browseId'], artist_details, order="Popularity"):
            releases.append({'browseId': release['browseId'], 'title': release.get('title', ''),
                             'name': release.get('title', ''), 'artists': release.get('artists') or artist,
                             'year': release.get('year') or '', 'type': release.get('type') or 'Album',
                             'thumbnails': release.get('thumbnails') or [],
                             'popularity': release['popularity']})
        def year(release):
            return int(release['year']) if str(release['year']).isdigit() else 0

        # Singles after everything else (albums, EPs...); newest first within each group.
        # sorted() is stable, so releases from the same year keep YouTube Music's order
        return sorted(releases, key=lambda release: (release['type'] == 'Single', -year(release)))

    def _artist_releases(self, artist_id: str, artist_details: dict = None, order: str = None) -> list[dict]:
        """
        An artist's albums and singles, each once.

        A section with a 'browseId' has more releases than the artist page shows; they
        are fetched with the section's 'params', without which YouTube Music returns every
        release (so albums and singles would each be listed twice), in the given `order`
        ("Recency", "Popularity", "Alphabetical order"; None for YouTube Music's default).
        Each release gets its 'popularity': its place in its section's order.
        """
        if artist_details is None:
            artist_details = self.ytmusic.get_artist(artist_id)
        releases = []
        seen = set()
        for audio_type, default_type in (("albums", "Album"), ("singles", "Single")):
            section = artist_details.get(audio_type)
            if not section:
                continue
            items = section.get('results') or []
            if section.get('browseId'):
                items = self.ytmusic.get_artist_albums(section['browseId'], params=section.get('params'),
                                                       limit=None, order=order)
            for rank, item in enumerate(items):
                if item.get('browseId') and item['browseId'] not in seen:
                    seen.add(item['browseId'])
                    releases.append({**item, 'type': item.get('type') or default_type, 'popularity': rank})
        return releases

    def _album_tracks(self, album_id: str) -> list[dict]:
        """The playable tracks of an album as SONG results (see `list_tracks`)."""
        album = self.ytmusic.get_album(album_id)
        album_ref = {'id': album_id, 'name': album['title']}
        tracks = []
        for track in album['tracks']:
            if not track.get('videoId'):
                continue  # not available
            tracks.append({'videoId': track['videoId'], 'title': track['title'], 'name': track['title'],
                           'artists': track.get('artists') or album.get('artists') or [],
                           'album': album_ref, 'thumbnails': album.get('thumbnails') or []})
        return tracks

    def _get_discography_by_artist_id(self, artist_id:str) -> dict:
        """
        Generator that yields metadata for an artist's entire discography.

        Iterates through all albums and singles associated with the given artist ID on YouTube Music.

        Args:
            artist_id (str): The YouTube Music artist browse ID.

        Yields:
            dict: A `track_info` dictionary for each track in the artist's discography.
        """
        for album in self._artist_releases(artist_id):
            yield from self._get_album_metadata(album['browseId'])


    def backup_library(self) -> str:
        """
        Creates a JSON backup of the current library's track metadata.

        Scans the library for downloaded audio files, extracts their current tags, 
        and saves them to a timestamped backup file in the hidden `.muzlib` directory.

        Returns:
            str: The filepath of the generated backup JSON file.
        """
        track_metadata = []
        audio_files = files_utils.find_audio_files(self.library_path)
        for audio_path in audio_files:
            track_info = tag_utils.get_tag(str(audio_path))

            audio_rpath = os.path.relpath(str(audio_path), start=self.library_path)
            name = os.path.splitext(audio_rpath)[0]
            track_info['path'] = name

            track_metadata.append(track_info)


        formatted_timestamp = time.strftime('%Y%m%d%H%M%S', time.localtime())
        backup_path = os.path.join(self.info_path, f'{self._backup_path_prefix}{formatted_timestamp}.json')

        with open(backup_path, "w", encoding="utf-8") as file:
            json.dump(track_metadata, file, indent=4, ensure_ascii=False)

        return backup_path

    def restore_library(self, backup_filepath: str):
        """
        Restores music library from a backup file.

        Args:
            backup_filepath (str): The absolute or relative path to the backup JSON file.
        """
        if not os.path.exists(backup_filepath):
            print(f"File {backup_filepath} doesn't exist.")
            return
        if not os.path.isfile(backup_filepath):
            print(f"File {backup_filepath} is directory.")
            return

        track_metadata = []
        with open(backup_filepath, "r", encoding="utf-8") as file:
            track_metadata = json.load(file)

        for track_info in track_metadata:
            self.download_by_track_info(track_info)

    def download_track(self, track_info: dict) -> str | None:
        """
        Downloads a track using yt-dlp, applies ID3/Vorbis tags, and moves it 
        to the structured library folder.

        If the download fails, the track is logged in a `missing.json` file 
        for future review and a `DownloadError` is raised.

        Args:
            track_info (dict): The populated metadata dictionary for the target track.

        Returns:
            str or None: The final saved path of the audio file, or None if skipped
                (no track ID, or already downloaded while `skip_downloaded` is on).

        Raises:
            DownloadError: If downloading, tagging or moving the track failed.
        """
        track_id = track_info.get('ytm_id','')
        if not track_id:
            return None

        if self.use_db and track_id in self.db:
            return None

        try:
            self._converting_track_id = None
            self.__download_track_youtube(track_id)

            file_path = os.path.join(self.tmp_path, f"{track_id}{self.extension}")

            # Add tag to the track
            self._report_progress(DownloadProgress(track_id, Stage.TAGGING))
            tag_utils.add_tag(file_path,track_info)

            # Rename and move track
            new_path = self.__move_downloaded_track(track_id, track_info)

            # Save database
            self.db[track_id] = track_info['track_artists_str'] + " - " + track_info['track_name']
            self.__write_db()
        except Exception as e:
            self.__add_missing(track_info)
            message = f"Error downloading track {track_info.get('track_name','Unknown')} with id {track_id}: {e}"
            logging_utils.logger.error(message)
            raise DownloadError(message, track_info) from e

        self._report_progress(DownloadProgress(track_id, Stage.DONE))
        return new_path

    def download_by_track_info(self, track_info: dict):
        """
        Same as `download_track`, but prints download errors instead of raising them.

        Kept for front-ends written against the original API.

        Args:
            track_info (dict): The populated metadata dictionary for the target track.

        Returns:
            str or None: The final saved path of the audio file, or None if skipped/failed.
        """
        try:
            return self.download_track(track_info)
        except DownloadError as e:
            print(e)
            return None

    def __add_missing(self, track_info: dict):
        """
        Appends a track that failed to download to the library's `missing.json` file.

        Args:
            track_info (dict): The metadata of the track that failed.
        """
        missing_path = os.path.join(self.library_path, self.missing_path)

        if os.path.exists(missing_path):
            with open(missing_path, "r", encoding="utf-8") as file:
                missing_track_metadata = json.load(file)
            missing_track_metadata.append(track_info)
        else:
            missing_track_metadata = [track_info]

        with open(missing_path, "w", encoding="utf-8") as file:
            json.dump(missing_track_metadata, file, indent=4, ensure_ascii=False)

    def _report_progress(self, event: DownloadProgress):
        """Passes a progress event to the `progress_hook`, if one was given."""
        if self.progress_hook is not None:
            self.progress_hook(event)

    def _on_ydl_progress(self, status: dict):
        """Translates yt-dlp download progress into `DownloadProgress` events."""
        if status.get('status') != 'downloading':
            return
        self._report_progress(DownloadProgress(
            track_id=status.get('info_dict', {}).get('id', ''),
            stage=Stage.DOWNLOADING,
            downloaded_bytes=status.get('downloaded_bytes'),
            total_bytes=status.get('total_bytes') or status.get('total_bytes_estimate'),
        ))

    def _on_ydl_postprocessor(self, status: dict):
        """
        Translates the start of yt-dlp post-processing (FFmpeg) into a `DownloadProgress` event.

        yt-dlp runs several post-processors per track, so only the first one is reported.
        """
        track_id = status.get('info_dict', {}).get('id', '')
        if status.get('status') != 'started' or track_id == self._converting_track_id:
            return
        self._converting_track_id = track_id
        self._report_progress(DownloadProgress(track_id=track_id, stage=Stage.CONVERTING))

    def __move_downloaded_track(self, track_id: str, track_info: dict) -> str:
        """
        Moves and renames a downloaded track from the temp folder to its final location.

        Formats the filename and creates nested artist and album directories based on 
        the track metadata. Handles duplicates by placing them in a 'DUPLICATE' folder.

        Args:
            track_id (str): The YouTube Music ID used for the temporary filename.
            track_info (dict): The track's metadata to determine the folder structure.

        Returns:
            str: The final destination path of the sanitized file.
        """
        file_path = os.path.join(self.tmp_path, f"{track_id}{self.extension}")

        # Specify filename
        new_filename = text_utils.sanitize_filename(track_info['track_artists_str'] + " - " + track_info['track_name'])
        if track_info['track_number']:
            new_filename = f"{track_info['track_number']}. {new_filename}"

        artist_dir = text_utils.sanitize_filename(track_info['track_artists'][0])

        album_dir = ''
        if track_info['total_tracks']:
            album_dir = text_utils.sanitize_filename(f"[{track_info['release_date']}] {track_info['album_name']}")

        # Join path components
        new_path = os.path.join(artist_dir, album_dir, new_filename)

        # If file exists
        if os.path.exists(os.path.join(self.library_path,new_path + self.extension)):
            new_path = os.path.join("DUPLICATE", new_path)

        # If there is specified path in track_info
        if 'path' in track_info:
            new_path = os.path.normpath(track_info['path'])

        new_path = os.path.join(self.library_path, new_path + self.extension)

        os.makedirs(os.path.dirname(new_path), exist_ok=True)
        shutil.move(file_path, new_path)

        return new_path


    def __download_track_youtube(self,track_id):
        """
        Executes the yt-dlp download for a specific YouTube Music track ID.

        Args:
            track_id (str): The unique YouTube Music video/track ID.
        """

        # Construct the URL for YouTube Music
        track_url = f"https://music.youtube.com/watch?v={track_id}"

        # YouTube now and then refuses the stream address it handed out (HTTP 403);
        # asking again gets a new one, which usually works
        for attempt in range(_FORBIDDEN_RETRIES + 1):
            try:
                self.ydl.download([track_url])
                return
            except yt_dlp.utils.DownloadError as e:
                if "HTTP Error 403" not in str(e) or attempt == _FORBIDDEN_RETRIES:
                    raise
                logging_utils.logger.warning(
                    f"HTTP 403 for {track_id}, trying again ({attempt + 1}/{_FORBIDDEN_RETRIES})")
                time.sleep(_FORBIDDEN_RETRY_DELAY)

    def __write_db(self):
        """
        Saves the current state of the downloaded tracks dictionary to the `.muzlib/db.json` file.
        """
        # write database to the db.json file
        with open(self.db_path, "w", encoding="utf-8") as file:
            json.dump(self.db, file, indent=4, ensure_ascii=False)

    def __load_db(self):
        """
        Loads the downloaded tracks database from `.muzlib/db.json`, creating the file if it doesn't exist.
        """
        # fetch database from db.json file
        if not os.path.exists(self.db_path) or not os.path.isfile(self.db_path):
            self.__write_db()

        with open(self.db_path, "r", encoding="utf-8") as file:
            self.db = json.load(file)
