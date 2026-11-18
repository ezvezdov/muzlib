"""Tests for Muzlib.list_tracks and for finding one song on its album."""

from unittest.mock import MagicMock, mock_open, patch

import pytest

from muzlib.muzlib import Muzlib, SearchType

DAFT_PUNK = [{"name": "Daft Punk", "id": "UCdaftpunk"}]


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


def album(title, *tracks, artists=DAFT_PUNK):
    return {"title": title, "artists": artists, "thumbnails": [{"url": f"{title}.jpg", "width": 60}],
            "trackCount": len(tracks), "year": "2001",
            "tracks": [{"videoId": video_id, "title": name, "artists": artists, "trackNumber": i}
                       for i, (video_id, name) in enumerate(tracks, start=1)]}


def test_album_tracks_become_songs(ml):
    ml.ytmusic.get_album.return_value = album("Discovery", ("v1", "One More Time"), ("v2", "Aerodynamic"))

    tracks = ml.list_tracks({"browseId": "MPREb_disc"}, SearchType.ALBUM)

    assert [t["videoId"] for t in tracks] == ["v1", "v2"]
    assert tracks[0] == {"videoId": "v1", "title": "One More Time", "name": "One More Time", "artists": DAFT_PUNK,
                         "album": {"id": "MPREb_disc", "name": "Discovery"},
                         "thumbnails": [{"url": "Discovery.jpg", "width": 60}]}


def test_unavailable_album_tracks_are_left_out(ml):
    ml.ytmusic.get_album.return_value = album("Discovery", ("v1", "One More Time"), (None, "Gone"))

    assert [t["title"] for t in ml.list_tracks({"browseId": "MPREb_disc"}, SearchType.ALBUM)] == ["One More Time"]


def test_a_song_lists_itself(ml):
    song = {"videoId": "v1", "title": "Voyager"}
    assert ml.list_tracks(song, SearchType.SONG) == [song]
    ml.ytmusic.get_album.assert_not_called()


def test_artist_lists_albums_then_singles_without_repeats(ml):
    ml.ytmusic.get_artist.return_value = {
        "albums": {"browseId": None, "results": [{"browseId": "MPREb_disc"}]},
        "singles": {"browseId": "MPADsingles", "results": []},
    }
    ml.ytmusic.get_artist_albums.return_value = [{"browseId": "MPREb_single1"}, {"browseId": "MPREb_single2"}]
    albums = {
        "MPREb_disc": album("Discovery", ("v1", "One More Time"), ("v2", "Aerodynamic")),
        # Same song as on the album, but released as a single with its own video ID
        "MPREb_single1": album("One More Time", ("s1", "One More Time")),
        "MPREb_single2": album("Something", ("s2", "Something About Us")),
    }
    ml.ytmusic.get_album.side_effect = lambda album_id: albums[album_id]

    tracks = ml.list_tracks({"browseId": "UCdaftpunk"}, SearchType.ARTIST)

    ml.ytmusic.get_artist_albums.assert_called_once_with("MPADsingles", params=None, limit=None)
    assert [t["videoId"] for t in tracks] == ["v1", "v2", "s2"]
    assert tracks[2]["album"] == {"id": "MPREb_single2", "name": "Something"}


def test_a_song_is_found_on_its_album_by_video_id(ml):
    """Titles alone can match several tracks; the video ID picks the right one."""
    ml.ytmusic.get_album.return_value = album("Album", ("v1", "Intro"), ("v2", "Intro (Reprise)"))

    with patch("muzlib.muzlib.lyrics_utils.get_lyrics", return_value=""), \
            patch("muzlib.muzlib._get_image", return_value=""):
        tracks = list(ml._get_album_metadata("MPREb_a", single_id="v2", single_name="Daft Punk - Intro (Reprise)"))

    assert [t["ytm_id"] for t in tracks] == ["v2"]


def test_a_song_not_on_the_album_is_found_by_title(ml):
    """An official video's ID isn't on the album; its title still finds the track."""
    ml.ytmusic.get_album.return_value = album("Album", ("v1", "Intro"), ("v2", "Outro"))

    with patch("muzlib.muzlib.lyrics_utils.get_lyrics", return_value=""), \
            patch("muzlib.muzlib._get_image", return_value=""):
        tracks = list(ml._get_album_metadata("MPREb_a", single_id="omv", single_name="Daft Punk - Outro"))

    assert [t["ytm_id"] for t in tracks] == ["v2"]
