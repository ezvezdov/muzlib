"""Tests for downloading by link: parsing links and resolving them on YouTube Music."""

from unittest.mock import MagicMock, mock_open, patch

import pytest

from muzlib.errors import LinkError, UnsupportedLinkError
from muzlib.links import LinkType, ParsedLink, parse_link
from muzlib.muzlib import Muzlib, SearchType

VIDEO = "dQw4w9WgXcQ"
CHANNEL = "UCuAXFkgsw1L7xaCfnd5JJOw"
ALBUM = "MPREb_abcdefghijk"
ALBUM_PLAYLIST = "OLAK5uy_kabcdefghijklmnopqrstuvwxyz0123"


class TestParseLink:

    @pytest.mark.parametrize("link", [
        f"https://music.youtube.com/watch?v={VIDEO}",
        f"https://music.youtube.com/watch?v={VIDEO}&si=shareTracking",
        f"https://music.youtube.com/watch?v={VIDEO}&list={ALBUM_PLAYLIST}",
        f"https://www.youtube.com/watch?v={VIDEO}",
        f"https://m.youtube.com/watch?v={VIDEO}&t=42",
        f"https://youtu.be/{VIDEO}?si=x",
        f"music.youtube.com/watch?v={VIDEO}",
        f"  https://music.youtube.com/watch?v={VIDEO}  ",
    ])
    def test_song_links(self, link):
        assert parse_link(link) == ParsedLink(LinkType.SONG, VIDEO)

    @pytest.mark.parametrize("link, album_id", [
        (f"https://music.youtube.com/browse/{ALBUM}", ALBUM),
        (f"https://music.youtube.com/playlist?list={ALBUM_PLAYLIST}", ALBUM_PLAYLIST),
        (f"https://music.youtube.com/playlist?list={ALBUM_PLAYLIST}&si=x", ALBUM_PLAYLIST),
        (f"https://www.youtube.com/playlist?list={ALBUM_PLAYLIST}", ALBUM_PLAYLIST),
    ])
    def test_album_links(self, link, album_id):
        assert parse_link(link) == ParsedLink(LinkType.ALBUM, album_id)

    @pytest.mark.parametrize("link", [
        f"https://music.youtube.com/channel/{CHANNEL}",
        f"https://music.youtube.com/channel/{CHANNEL}?si=x",
        f"https://music.youtube.com/browse/{CHANNEL}",
        f"https://music.youtube.com/browse/MPLA{CHANNEL}",
        f"https://www.youtube.com/channel/{CHANNEL}/",
    ])
    def test_artist_links(self, link):
        assert parse_link(link) == ParsedLink(LinkType.ARTIST, CHANNEL)

    @pytest.mark.parametrize("link", [
        "https://music.youtube.com/playlist?list=PLabcdefghijklmnop",
        "https://music.youtube.com/playlist?list=RDCLAK5uy_abcdef",
        "https://music.youtube.com/browse/VLPLabcdefghijklmnop",
        "https://www.youtube.com/watch?list=PLabcdefghijklmnop",
    ])
    def test_playlists_are_not_supported_yet(self, link):
        with pytest.raises(UnsupportedLinkError, match="Playlists"):
            parse_link(link)

    @pytest.mark.parametrize("link", [
        "",
        "   ",
        "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC",
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "ftp://music.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://music.youtube.com/",
        "https://music.youtube.com/watch",
        "https://music.youtube.com/watch?v=short",
        "https://youtu.be/",
        "https://music.youtube.com/browse/FEmusic_home",
        "https://music.youtube.com/playlist",
        "https://www.youtube.com/@SomeArtist",
        "https://music.youtube.com/search?q=daft+punk",
        "daft punk get lucky",
    ])
    def test_unrecognised_links(self, link):
        with pytest.raises(LinkError) as error:
            parse_link(link)
        assert not isinstance(error.value, UnsupportedLinkError)


class TestResolveLink:

    @pytest.fixture
    @patch("muzlib.muzlib.os.makedirs")
    @patch("muzlib.muzlib.open", new_callable=mock_open, read_data='{}')
    @patch("muzlib.muzlib.yt_dlp.YoutubeDL")
    @patch("muzlib.muzlib.YTMusic")
    @patch("muzlib.muzlib.files_utils.get_tmp_folder", return_value="/tmp/muzlib")
    def ml(self, *mocks):
        ml = Muzlib(library_path="/fake/library")
        ml.ytmusic = MagicMock()
        return ml

    def test_song(self, ml):
        album = {"name": "Random Access Memories", "id": ALBUM}
        artists = [{"name": "Daft Punk"}, {"name": "Pharrell Williams"}]
        ml.ytmusic.get_watch_playlist.return_value = {"tracks": [
            {"videoId": VIDEO, "title": "Get Lucky", "artists": artists, "album": album}]}

        search_type, result = ml.resolve_link(f"https://music.youtube.com/watch?v={VIDEO}")

        assert search_type == SearchType.SONG
        assert result["title"] == "Daft Punk, Pharrell Williams - Get Lucky"
        assert result["name"] == "Get Lucky"
        assert result["videoId"] == VIDEO and result["album"] == album
        ml.ytmusic.get_watch_playlist.assert_called_once_with(VIDEO, limit=1)

    def test_music_video_uses_its_audio_counterpart(self, ml):
        audio = {"videoId": "audioTrack1", "title": "Get Lucky", "artists": [{"name": "Daft Punk"}],
                 "album": {"name": "RAM", "id": ALBUM}}
        ml.ytmusic.get_watch_playlist.return_value = {"tracks": [
            {"videoId": VIDEO, "title": "Get Lucky (Official Video)", "artists": [{"name": "Daft Punk"}],
             "album": None, "counterpart": audio}]}

        _, result = ml.resolve_link(f"https://youtu.be/{VIDEO}")

        assert result["videoId"] == "audioTrack1"
        assert result["album"]["id"] == ALBUM

    def test_official_video_without_counterpart_is_found_by_search(self, ml):
        audio = {"videoId": "audioTrack1", "title": "Get Lucky", "artists": [{"name": "Daft Punk"}],
                 "album": {"name": "RAM", "id": ALBUM}}
        ml.ytmusic.get_watch_playlist.side_effect = [
            {"tracks": [{"videoId": VIDEO, "title": "Get Lucky (Official Audio)", "artists": [{"name": "Daft Punk"}],
                         "videoType": "MUSIC_VIDEO_TYPE_OMV", "album": None}]},
            {"tracks": [{"videoId": VIDEO}]},  # _find_audio_counterpart's own lookup: no counterpart
            {"tracks": [audio]},
        ]
        ml.ytmusic.search.return_value = [{**audio, "videoType": "MUSIC_VIDEO_TYPE_ATV"}]

        _, result = ml.resolve_link(f"https://youtu.be/{VIDEO}")

        assert result["videoId"] == "audioTrack1"
        assert result["album"]["id"] == ALBUM

    def test_video_without_album_is_rejected(self, ml):
        ml.ytmusic.get_watch_playlist.return_value = {"tracks": [
            {"videoId": VIDEO, "title": "A vlog", "artists": [{"name": "Someone"}], "album": None}]}
        ml.ytmusic.search.return_value = []

        with pytest.raises(LinkError, match="no album"):
            ml.resolve_link(f"https://www.youtube.com/watch?v={VIDEO}")

    def test_album(self, ml):
        ml.ytmusic.get_album.return_value = {"title": "Discovery", "artists": [{"name": "Daft Punk"}]}

        search_type, result = ml.resolve_link(f"https://music.youtube.com/browse/{ALBUM}")

        assert search_type == SearchType.ALBUM
        assert result["browseId"] == ALBUM
        assert result["title"] == "Daft Punk - Discovery"
        assert result["name"] == "Discovery"

    def test_album_playlist_link_is_converted_to_the_album(self, ml):
        ml.ytmusic.get_album_browse_id.return_value = ALBUM
        ml.ytmusic.get_album.return_value = {"title": "Discovery", "artists": [{"name": "Daft Punk"}]}

        _, result = ml.resolve_link(f"https://music.youtube.com/playlist?list={ALBUM_PLAYLIST}")

        ml.ytmusic.get_album_browse_id.assert_called_once_with(ALBUM_PLAYLIST)
        assert result["browseId"] == ALBUM

    def test_artist(self, ml):
        ml.ytmusic.get_artist.return_value = {"name": "Daft Punk", "channelId": CHANNEL}

        search_type, result = ml.resolve_link(f"https://music.youtube.com/channel/{CHANNEL}")

        assert search_type == SearchType.ARTIST
        assert result == {"browseId": CHANNEL, "artist": "Daft Punk", "title": "Daft Punk",
                          "name": "Daft Punk", "thumbnails": []}

    def test_not_found_becomes_link_error(self, ml):
        ml.ytmusic.get_album.side_effect = Exception("HTTP 400")

        with pytest.raises(LinkError, match="Couldn't find this album"):
            ml.resolve_link(f"https://music.youtube.com/browse/{ALBUM}")

    def test_playlist_is_rejected_without_network(self, ml):
        with pytest.raises(UnsupportedLinkError):
            ml.resolve_link("https://music.youtube.com/playlist?list=PLabcdefghijklmnop")
        ml.ytmusic.assert_not_called()
        assert not ml.ytmusic.method_calls

    def test_result_feeds_the_download_pipeline(self, ml):
        """A resolved song routes to its album with the track's video ID, like a search result."""
        ml.ytmusic.get_watch_playlist.return_value = {"tracks": [
            {"videoId": VIDEO, "title": "Get Lucky", "artists": [{"name": "Daft Punk"}],
             "album": {"name": "RAM", "id": ALBUM}}]}
        search_type, result = ml.resolve_link(f"https://music.youtube.com/watch?v={VIDEO}")

        with patch.object(ml, "_get_album_metadata", return_value=iter([{"ytm_id": VIDEO}])) as album_metadata:
            assert list(ml.get_track_info(result, search_type)) == [{"ytm_id": VIDEO}]
        album_metadata.assert_called_once_with(ALBUM, single_id=VIDEO, single_name="Daft Punk - Get Lucky")
        assert ml.get_download_summary(result, search_type) == 1
