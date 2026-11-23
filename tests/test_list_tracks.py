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

    ml.ytmusic.get_artist_albums.assert_called_once_with("MPADsingles", params=None, limit=None, order=None)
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


ARTIST_PAGE = {
    "name": "Daft Punk",
    "albums": {"browseId": "MPADdp", "params": "albums-params", "results": []},
    "singles": {"browseId": "MPADdp", "params": "singles-params", "results": []},
}


def releases_by_params(browse_id, params=None, limit=None, order=None):
    """YouTube Music: the section's params pick albums or singles; none returns everything."""
    albums = [{"browseId": "MPREb_ram", "title": "Random Access Memories", "year": "2013", "type": "Album"}]
    singles = [{"browseId": "MPREb_gl", "title": "Get Lucky", "year": "2013", "type": "Single"}]
    return {"albums-params": albums, "singles-params": singles}.get(params, albums + singles)


def test_releases_are_listed_albums_first_with_types(ml):
    ml.ytmusic.get_artist.return_value = ARTIST_PAGE
    ml.ytmusic.get_artist_albums.side_effect = releases_by_params

    releases = ml.list_releases({"browseId": "UCdaftpunk"})

    assert [(r["title"], r["type"], r["year"]) for r in releases] == [
        ("Random Access Memories", "Album", "2013"), ("Get Lucky", "Single", "2013")]
    assert releases[0]["artists"] == [{"name": "Daft Punk", "id": "UCdaftpunk"}]


def test_each_section_is_fetched_with_its_params(ml):
    """Without params YouTube Music returns every release, so each would be listed twice."""
    ml.ytmusic.get_artist.return_value = ARTIST_PAGE
    ml.ytmusic.get_artist_albums.side_effect = releases_by_params

    ml.list_releases({"browseId": "UCdaftpunk"})

    params = [call.kwargs["params"] for call in ml.ytmusic.get_artist_albums.call_args_list]
    assert params == ["albums-params", "singles-params"]


def test_discography_size_counts_each_release_once(ml):
    ml.ytmusic.get_artist.return_value = ARTIST_PAGE
    ml.ytmusic.get_artist_albums.side_effect = releases_by_params
    ml.ytmusic.get_album.return_value = {"trackCount": 10}

    assert ml.get_download_summary({"browseId": "UCdaftpunk"}, SearchType.ARTIST) == 20


def test_releases_are_newest_first_within_albums_and_singles(ml):
    ml.ytmusic.get_artist.return_value = {"name": "Daft Punk", "albums": {"browseId": None, "results": [
        {"browseId": "a1", "title": "Homework", "year": "1997", "type": "Album"},
        {"browseId": "a2", "title": "Discovery", "year": "2001", "type": "Album"},
        {"browseId": "e1", "title": "Some EP", "year": "2013", "type": "EP"},
    ]}, "singles": {"browseId": None, "results": [
        {"browseId": "s1", "title": "Da Funk", "year": "1995", "type": "Single"},
        {"browseId": "s2", "title": "Get Lucky", "year": "2013", "type": "Single"},
        {"browseId": "s3", "title": "Unknown year", "year": "", "type": "Single"},
    ]}}

    titles = [r["title"] for r in ml.list_releases({"browseId": "UCdaftpunk"})]

    assert titles == ["Some EP", "Discovery", "Homework", "Get Lucky", "Da Funk", "Unknown year"]


def test_releases_carry_youtube_musics_popularity_rank(ml):
    ml.ytmusic.get_artist.return_value = ARTIST_PAGE
    popular_first = {"albums-params": [
        {"browseId": "MPREb_ram", "title": "Random Access Memories", "year": "2013", "type": "Album"},
        {"browseId": "MPREb_disc", "title": "Discovery", "year": "2001", "type": "Album"},
    ], "singles-params": [{"browseId": "MPREb_gl", "title": "Get Lucky", "year": "2013", "type": "Single"}]}
    ml.ytmusic.get_artist_albums.side_effect = lambda browse_id, params=None, limit=None, order=None: popular_first[params]

    releases = {r["title"]: r for r in ml.list_releases({"browseId": "UCdaftpunk"})}

    assert {call.kwargs["order"] for call in ml.ytmusic.get_artist_albums.call_args_list} == {"Popularity"}
    assert releases["Random Access Memories"]["popularity"] == 0
    assert releases["Discovery"]["popularity"] == 1
    assert releases["Get Lucky"]["popularity"] == 0


def test_artist_songs_come_from_the_artists_songs_list(ml):
    ml.ytmusic.get_artist.return_value = {"name": "Daft Punk", "songs": {"browseId": "VLOLAK5uy_songs", "results": []}}
    ml.ytmusic.get_playlist.return_value = {"tracks": [
        {"videoId": "v1", "title": "Instant Crush", "artists": DAFT_PUNK, "album": {"name": "RAM", "id": "MPREb_ram"},
         "thumbnails": [{"url": "ram.jpg"}]},
        {"videoId": None, "title": "Unavailable", "artists": DAFT_PUNK},
        {"videoId": "v1", "title": "Instant Crush", "artists": DAFT_PUNK},
        {"videoId": "v2", "title": "Da Funk", "artists": DAFT_PUNK, "album": None},
    ]}

    songs = ml.list_artist_songs({"browseId": "UCdaftpunk"})

    ml.ytmusic.get_playlist.assert_called_once_with("VLOLAK5uy_songs", limit=None)
    assert [s["videoId"] for s in songs] == ["v1", "v2"]
    assert songs[0] == {"videoId": "v1", "title": "Instant Crush", "name": "Instant Crush", "artists": DAFT_PUNK,
                        "album": {"name": "RAM", "id": "MPREb_ram"}, "thumbnails": [{"url": "ram.jpg"}]}


def test_artist_songs_fall_back_to_the_artist_page(ml):
    """Artists with few songs have no full list; the page's own songs are used."""
    page = {"name": "New artist", "songs": {"results": [{"videoId": "v1", "title": "First", "artists": DAFT_PUNK}]}}

    songs = ml.list_artist_songs({"browseId": "UCnew"}, artist_details=page)

    ml.ytmusic.get_artist.assert_not_called()
    ml.ytmusic.get_playlist.assert_not_called()
    assert [s["title"] for s in songs] == ["First"]


def test_releases_reuse_an_already_fetched_artist_page(ml):
    ml.ytmusic.get_artist_albums.side_effect = releases_by_params

    ml.list_releases({"browseId": "UCdaftpunk"}, artist_details=ARTIST_PAGE)

    ml.ytmusic.get_artist.assert_not_called()
