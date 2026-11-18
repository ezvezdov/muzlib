"""Exceptions raised by the Muzlib core.

Front-ends (CLI, desktop, Android) can catch `MuzlibError` to handle every
expected failure, or the subclasses to react to specific ones.
"""


class MuzlibError(Exception):
    """Base class for all expected Muzlib failures."""


class LibraryError(MuzlibError):
    """The music library directory or its metadata files can't be used."""


class DownloadError(MuzlibError):
    """
    Downloading, tagging or storing a single track failed.

    Attributes:
        track_info (dict): The metadata of the track that failed.
    """

    def __init__(self, message: str, track_info: dict):
        super().__init__(message)
        self.track_info = track_info


class LinkError(MuzlibError):
    """A link isn't a recognised YouTube Music link, or what it points to can't be found."""


class UnsupportedLinkError(LinkError):
    """A recognised link to something muzlib can't download yet (e.g. a playlist)."""
