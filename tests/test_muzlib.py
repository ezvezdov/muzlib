"""Test suite for the Muzlib core classes and functions."""

import base64
import json
import os
from unittest.mock import patch, MagicMock, mock_open
import pytest

# Adjust this import to match your project structure
from muzlib.muzlib import _get_image, SearchType, Muzlib, BUNDLED_COOKIE_FILE
from muzlib.errors import DownloadError, LibraryError
from muzlib.progress import DownloadProgress, Stage

class TestGetImage:
    """Test suite for the module-level helper functions and Enums."""

    @patch("muzlib.muzlib.requests.get")
    def test_get_image_success(self, mock_get):
        """Test that an image is successfully downloaded and base64 encoded."""
        # Arrange
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"fake_image_data"
        mock_get.return_value = mock_response

        # Act
        result = _get_image("http://fakeurl.com/image.jpg")

        # Assert
        expected_b64 = base64.b64encode(b"fake_image_data").decode('utf-8')
        assert result == expected_b64
        mock_get.assert_called_once_with("http://fakeurl.com/image.jpg", timeout=10)

    @patch("muzlib.muzlib.time.sleep")  # Mock sleep to speed up the test
    @patch("muzlib.muzlib.requests.get")
    def test_get_image_retry_failure(self, mock_get, mock_sleep):
        """Test that the function retries on failure and eventually returns an empty string."""
        # Arrange
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_get.return_value = mock_response

        # Act
        result = _get_image("http://fakeurl.com/image.jpg", retries=3, delay=1)

        # Assert
        assert result == ''
        assert mock_get.call_count == 3  # It should have retried 3 times
        assert mock_sleep.call_count == 3 # It should have slept between retries


def test_SearchType_enum():
    """Test that the SearchType enum evaluates to the correct API strings[cite: 1]."""
    assert SearchType.ARTIST == "artists"
    assert SearchType.ALBUM == "albums"
    assert SearchType.SONG == "songs"


class TestMuzlibClass:
    """Test suite for the main Muzlib downloader class."""

    @pytest.fixture
    @patch("muzlib.muzlib.os.makedirs")
    @patch("muzlib.muzlib.open", new_callable=mock_open, read_data='{}')
    @patch("muzlib.muzlib.yt_dlp.YoutubeDL")
    @patch("muzlib.muzlib.YTMusic")
    @patch("muzlib.muzlib.files_utils.get_tmp_folder", return_value="/tmp/muzlib")
    def muzlib_instance(self, *mocks):
        """Fixture to provide a mocked Muzlib instance for testing."""
        # Instantiate without touching the real disk or network
        return Muzlib(library_path="/fake/library", audio_format="mp3")

    def test_artist_rename(self, muzlib_instance):
        """Test the custom artist renaming logic[cite: 1]."""
        # Inject some fake rename data
        muzlib_instance.artists_rename = {"Old Name": "New Name"}

        assert muzlib_instance._artist_rename("Old Name") == "New Name"
        assert muzlib_instance._artist_rename("Unknown Artist") == "Unknown Artist"

    def test_search_routing(self, muzlib_instance):
        """Test that the search method formats the query string correctly based on SearchType[cite: 1]."""

        # Test ARTIST search
        muzlib_instance.search(SearchType.ARTIST, artist_name="Daft Punk")
        muzlib_instance.ytmusic.search.assert_called_with("Daft Punk", filter="artists", limit=20)

        # Test ALBUM search
        muzlib_instance.search(SearchType.ALBUM, artist_name="Daft Punk", album_name="Discovery")
        muzlib_instance.ytmusic.search.assert_called_with("Daft Punk – Discovery", filter="albums", limit=20)

        # Test SONG search
        muzlib_instance.search(SearchType.SONG, artist_name="Daft Punk", song_name="Get Lucky")
        muzlib_instance.ytmusic.search.assert_called_with("Daft Punk – Get Lucky", filter="songs", limit=20)

        # Free-text SONG search (one search box, no separate title)
        muzlib_instance.search(SearchType.SONG, artist_name="daft punk get lucky")
        muzlib_instance.ytmusic.search.assert_called_with("daft punk get lucky", filter="songs", limit=20)

    def test_get_download_summary_album(self, muzlib_instance):
        """Test that track counts are correctly extracted for an album[cite: 1]."""
        # Arrange
        muzlib_instance.ytmusic.get_album.return_value = {'trackCount': 12}
        search_result = {'browseId': 'album123'}

        # Act
        count = muzlib_instance.get_download_summary(search_result, SearchType.ALBUM)

        # Assert
        assert count == 12
        muzlib_instance.ytmusic.get_album.assert_called_once_with('album123')


class TestMuzlibPort:
    """Tests for the API front-ends use: configuration, typed errors and progress events."""

    TRACK = {
        'ytm_id': 'abc123', 'track_name': 'Song', 'track_artists': ['Artist'],
        'track_artists_str': 'Artist', 'track_number': '', 'total_tracks': '',
        'release_date': '', 'album_name': '',
    }

    @pytest.fixture
    def make_muzlib(self, tmp_path):
        """Factory for a Muzlib on a real temporary library, with the network mocked out."""
        tmp_dir = tmp_path / "tmp"
        tmp_dir.mkdir()
        patches = [
            patch("muzlib.muzlib.YTMusic"),
            patch("muzlib.muzlib.yt_dlp.YoutubeDL"),
            patch("muzlib.muzlib.files_utils.get_tmp_folder", return_value=str(tmp_dir)),
        ]
        mocks = [p.start() for p in patches]
        self.mock_ydl_class = mocks[1]

        def factory(**kwargs):
            return Muzlib(str(tmp_path / "library"), **kwargs)

        yield factory
        for p in patches:
            p.stop()

    @staticmethod
    def fake_download(ml, track_id="abc123"):
        """Makes the mocked yt-dlp 'download' a file the way the real one would."""
        def download(_urls):
            with open(os.path.join(ml.tmp_path, f"{track_id}{ml.extension}"), "wb") as f:
                f.write(b"audio")
        ml.ydl.download.side_effect = download

    @patch("muzlib.muzlib.time.sleep")
    def test_forbidden_stream_is_tried_again(self, _sleep, make_muzlib):
        """YouTube sometimes refuses a stream (HTTP 403); a new attempt gets a new one."""
        import yt_dlp
        ml = make_muzlib()
        ml.ydl.download.side_effect = [yt_dlp.utils.DownloadError("ERROR: unable to download video data: HTTP Error 403: Forbidden"), None]

        ml._Muzlib__download_track_youtube("abc123")

        assert ml.ydl.download.call_count == 2

    @patch("muzlib.muzlib.time.sleep")
    def test_forbidden_stream_gives_up_after_retries(self, _sleep, make_muzlib):
        import yt_dlp
        ml = make_muzlib()
        ml.ydl.download.side_effect = yt_dlp.utils.DownloadError("HTTP Error 403: Forbidden")

        with pytest.raises(yt_dlp.utils.DownloadError):
            ml._Muzlib__download_track_youtube("abc123")
        assert ml.ydl.download.call_count == 3

    def test_other_download_errors_are_not_retried(self, make_muzlib):
        import yt_dlp
        ml = make_muzlib()
        ml.ydl.download.side_effect = yt_dlp.utils.DownloadError("Video unavailable")

        with pytest.raises(yt_dlp.utils.DownloadError):
            ml._Muzlib__download_track_youtube("abc123")
        assert ml.ydl.download.call_count == 1

    def test_ydl_options_and_cookie_file_override_defaults(self, make_muzlib):
        """Extra yt-dlp options and the cookie file are passed to yt-dlp."""
        runtimes = {"quickjs": {"path": "/bin/qjs"}}
        make_muzlib(cookie_file="/data/cookies.txt", ydl_options={"js_runtimes": runtimes, "retries": 1})

        opts = self.mock_ydl_class.call_args[0][0]
        assert opts["cookiefile"] == "/data/cookies.txt"
        assert opts["js_runtimes"] == runtimes
        assert opts["retries"] == 1
        assert opts["format"] == "bestaudio[acodec=opus]/bestaudio"

    def test_no_cookies_by_default(self, make_muzlib):
        """Without a cookie file, yt-dlp gets no cookies at all."""
        make_muzlib()
        opts = self.mock_ydl_class.call_args[0][0]
        assert "cookiefile" not in opts

    def test_bundled_cookie_file_exists(self):
        """BUNDLED_COOKIE_FILE points at the cookies shipped with muzlib."""
        assert BUNDLED_COOKIE_FILE.endswith(os.path.join("muzlib", "assets", "cookies.txt"))
        assert os.path.isfile(BUNDLED_COOKIE_FILE)

    def test_ydl_options_can_turn_cookies_off(self, make_muzlib):
        """ydl_options={"cookiefile": None} still means no cookies (used by muzlib-android)."""
        make_muzlib(cookie_file=BUNDLED_COOKIE_FILE, ydl_options={"cookiefile": None})
        opts = self.mock_ydl_class.call_args[0][0]
        assert opts["cookiefile"] is None

    def test_unusable_library_raises_library_error(self, tmp_path):
        """A library path that can't be created raises LibraryError instead of failing later."""
        blocker = tmp_path / "file"
        blocker.write_text("not a directory")
        with patch("muzlib.muzlib.YTMusic"), patch("muzlib.muzlib.yt_dlp.YoutubeDL"):
            with pytest.raises(LibraryError):
                Muzlib(str(blocker / "library"))

    @patch("muzlib.muzlib.tag_utils.add_tag")
    def test_download_track_success_reports_progress(self, mock_add_tag, make_muzlib):
        """A successful download is tagged, moved into the library and reported as DONE."""
        events = []
        ml = make_muzlib(progress_hook=events.append)
        self.fake_download(ml)

        path = ml.download_track(dict(self.TRACK))

        assert path == os.path.join(ml.library_path, "Artist", "Artist - Song.opus")
        assert os.path.isfile(path)
        mock_add_tag.assert_called_once()
        assert ml.db == {"abc123": "Artist - Song"}
        assert [e.stage for e in events] == [Stage.TAGGING, Stage.DONE]
        assert all(e.track_id == "abc123" for e in events)

    def test_download_track_failure_raises_and_records_missing(self, make_muzlib):
        """A failing download raises DownloadError carrying the track, and is added to missing.json."""
        ml = make_muzlib()
        ml.ydl.download.side_effect = RuntimeError("HTTP 403")

        with pytest.raises(DownloadError, match="HTTP 403") as excinfo:
            ml.download_track(dict(self.TRACK))

        assert excinfo.value.track_info["ytm_id"] == "abc123"
        with open(os.path.join(ml.library_path, "missing.json"), encoding="utf-8") as f:
            assert [t["ytm_id"] for t in json.load(f)] == ["abc123"]

    def test_download_by_track_info_keeps_original_behaviour(self, make_muzlib, capsys):
        """The original API still prints the error and returns None instead of raising."""
        ml = make_muzlib()
        ml.ydl.download.side_effect = RuntimeError("HTTP 403")

        assert ml.download_by_track_info(dict(self.TRACK)) is None
        assert "HTTP 403" in capsys.readouterr().out

    def test_download_track_skips_known_tracks(self, make_muzlib):
        """With skip_downloaded, tracks already in the database aren't downloaded again."""
        ml = make_muzlib(skip_downloaded=True)
        ml.db = {"abc123": "Artist - Song"}

        assert ml.download_track(dict(self.TRACK)) is None
        ml.ydl.download.assert_not_called()

    def test_ydl_hooks_translate_to_progress_events(self, make_muzlib):
        """yt-dlp download and post-processing hooks become DownloadProgress events."""
        events = []
        ml = make_muzlib(progress_hook=events.append)
        opts = self.mock_ydl_class.call_args[0][0]
        progress_hook, = opts["progress_hooks"]
        postprocessor_hook, = opts["postprocessor_hooks"]

        progress_hook({"status": "downloading", "info_dict": {"id": "abc123"},
                       "downloaded_bytes": 512, "total_bytes_estimate": 2048})
        progress_hook({"status": "finished", "info_dict": {"id": "abc123"}})
        postprocessor_hook({"status": "started", "info_dict": {"id": "abc123"}})
        postprocessor_hook({"status": "finished", "info_dict": {"id": "abc123"}})
        # yt-dlp runs more post-processors (e.g. MoveFiles) for the same track
        postprocessor_hook({"status": "started", "info_dict": {"id": "abc123"}})

        assert events == [
            DownloadProgress("abc123", Stage.DOWNLOADING, downloaded_bytes=512, total_bytes=2048),
            DownloadProgress("abc123", Stage.CONVERTING),
        ]

    def test_invalid_search_type_raises(self, make_muzlib):
        """An unknown search type is a programming error and raises ValueError."""
        ml = make_muzlib()
        with pytest.raises(ValueError):
            list(ml.get_track_info({}, "playlists"))
