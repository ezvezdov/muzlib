"""Tests for Muzlib.search_all: songs, albums and artists in YouTube Music's own order."""

from unittest.mock import MagicMock, mock_open, patch

import pytest

from muzlib.muzlib import Muzlib, SearchType

DAFT_PUNK = {"name": "Daft Punk", "id": "UCdaftpunk"}


@pytest.fixture
@patch("muzlib.muzlib.os.makedirs")
@patch("muzlib.muzlib.open", new_callable=mock_open, read_data='{}')
@patch("muzlib.muzlib.yt_dlp.YoutubeDL")
@patch("muzlib.muzlib.YTMusic")
@patch("muzlib.muzlib.files_utils.get_tmp_folder", return_value="/tmp/muzlib")
def ml(*mocks):
    ml = Muzlib(library_path="/fake/library")
    ml.ytmusic = MagicMock()
    return ml


def song(video_id, title, artists=(DAFT_PUNK,), category=None):
    return {"resultType": "song", "category": category, "videoId": video_id, "title": title,
            "artists": list(artists), "album": None}


def test_unfiltered_search_order_is_kept_and_other_types_dropped(ml):
    ml.ytmusic.search.return_value = [
        {"resultType": "artist", "category": "Top result", "artists": [DAFT_PUNK]},
        song("s1", "Voyager", artists=[]),
        song("s2", "Aerodynamic", artists=[]),
        {"resultType": "album", "category": None, "title": "Discovery", "artists": [DAFT_PUNK], "browseId": "MPREb_1"},
        {"resultType": "playlist", "category": None, "title": "Best of", "browseId": "VLPL1"},
        {"resultType": "video", "category": None, "title": "Da Funk", "videoId": "v1", "artists": [DAFT_PUNK],
         "videoType": "MUSIC_VIDEO_TYPE_OMV"},
        {"resultType": "episode", "category": None, "title": "Podcast", "videoId": "e1"},
        song("s3", "Get Lucky", artists=[]),
        {"resultType": "artist", "category": None, "artist": "Pharrell", "browseId": "UCpharrell"},
    ]

    results = ml.search_all("daft punk")

    ml.ytmusic.search.assert_called_once_with("daft punk", limit=20)
    assert [(st, r.get("videoId") or r.get("browseId")) for st, r in results] == [
        (SearchType.ARTIST, "UCdaftpunk"), (SearchType.SONG, "s1"), (SearchType.SONG, "s2"),
        (SearchType.ALBUM, "MPREb_1"), (SearchType.SONG, "s3"), (SearchType.ARTIST, "UCpharrell")]


def test_top_result_artist_gets_name_and_id_and_names_its_songs(ml):
    ml.ytmusic.search.return_value = [
        {"resultType": "artist", "category": "Top result", "artists": [DAFT_PUNK]},
        song("s1", "Voyager", artists=[]),
        {"resultType": "album", "category": None, "title": "Discovery", "artists": [DAFT_PUNK], "browseId": "MPREb_1"},
        song("s2", "Unknown", artists=[]),  # not right under the top result: left without artist
    ]

    results = ml.search_all("daft punk")

    artist = results[0][1]
    assert artist["artist"] == "Daft Punk" and artist["browseId"] == "UCdaftpunk"
    assert results[1][1]["artists"] == [DAFT_PUNK]
    assert results[3][1]["artists"] == []
    titles = [next(ml.go_though_search_results([dict(r)], st))["title"] for st, r in results]
    assert titles[:2] == ["Daft Punk", "Daft Punk - Voyager"]


def test_top_result_music_video_becomes_a_song(ml):
    ml.ytmusic.search.return_value = [
        {"resultType": "video", "category": "Top result", "videoId": "omv", "title": "Get Lucky (Official Audio)",
         "artists": [DAFT_PUNK], "videoType": "MUSIC_VIDEO_TYPE_OMV"},
        {"resultType": "artist", "category": None, "artist": "Pharrell", "browseId": "UCpharrell"},
    ]

    results = ml.search_all("get lucky")

    assert results[0][0] == SearchType.SONG and results[0][1]["videoId"] == "omv"


def test_fan_video_top_result_is_dropped(ml):
    ml.ytmusic.search.return_value = [
        {"resultType": "video", "category": "Top result", "videoId": "ugc", "title": "Get Lucky 10 min loop",
         "artists": [{"name": "fan"}], "videoType": "MUSIC_VIDEO_TYPE_UGC"},
    ]

    assert ml.search_all("get lucky") == []


def test_top_video_is_replaced_by_the_same_song(ml):
    ml.ytmusic.search.return_value = [
        {"resultType": "video", "category": "Top result", "videoId": "omv",
         "title": "Get Lucky (Official Audio) (feat. Pharrell Williams)", "artists": [DAFT_PUNK],
         "videoType": "MUSIC_VIDEO_TYPE_OMV"},
        {"resultType": "artist", "category": None, "artist": "Daft Punk", "browseId": "UCdaftpunk"},
        song("atv", "Get Lucky (feat. Pharrell Williams)"),
    ]

    results = ml.search_all("get lucky")

    assert [r.get("videoId") or r.get("browseId") for _, r in results] == ["atv", "UCdaftpunk"]


def test_duplicates_are_listed_once(ml):
    ml.ytmusic.search.return_value = [
        {"resultType": "artist", "category": "Top result", "artists": [DAFT_PUNK]},
        {"resultType": "artist", "category": None, "artist": "Daft Punk", "browseId": "UCdaftpunk"},
    ]

    assert len(ml.search_all("daft punk")) == 1


def test_song_without_album_is_looked_up_when_downloaded(ml):
    """search_all songs have no album; get_track_info finds it through the song's video ID."""
    ml.ytmusic.get_watch_playlist.return_value = {"tracks": [
        {"videoId": "s1", "title": "Voyager", "artists": [DAFT_PUNK], "album": {"name": "Discovery", "id": "MPREb_1"}}]}

    with patch.object(ml, "_get_album_metadata", return_value=iter([{"ytm_id": "s1"}])) as album_metadata:
        assert list(ml.get_track_info(song("s1", "Voyager"), SearchType.SONG)) == [{"ytm_id": "s1"}]

    ml.ytmusic.get_watch_playlist.assert_called_once_with("s1", limit=1)
    album_metadata.assert_called_once_with("MPREb_1", single_id="s1", single_name="Daft Punk - Voyager")
