"""Tests for the CLI's download-by-link options."""

from unittest.mock import MagicMock, patch

import pytest

from muzlib import cli
from muzlib.errors import LinkError
from muzlib.muzlib import SearchType, BUNDLED_COOKIE_FILE

LINK = "https://music.youtube.com/watch?v=dQw4w9WgXcQ"


def parse(*argv):
    with patch("sys.argv", ["muzlib", *argv]):
        return cli.process_arguments()


class TestArguments:

    def test_link_argument(self):
        assert parse("--link", LINK).link == LINK

    def test_link_allows_non_interactive_without_download_type(self):
        args = parse("--link", LINK, "--non_interactive")
        assert args.non_interactive and not args.download_type

    def test_non_interactive_still_needs_a_download_type_or_link(self):
        with pytest.raises(SystemExit):
            parse("--non_interactive")

    @pytest.mark.parametrize("extra", [["-d", "song"], ["--artist", "Daft Punk"], ["--album", "RAM"], ["--song", "x"]])
    def test_link_cannot_be_combined_with_search_options(self, extra):
        with pytest.raises(SystemExit):
            parse("--link", LINK, *extra)


class TestCookies:

    def test_no_cookies_by_default(self):
        assert parse().cookies is None

    def test_cookies_without_a_file_uses_the_bundled_ones(self):
        assert parse("--cookies").cookies == BUNDLED_COOKIE_FILE

    def test_cookies_with_a_file(self):
        assert parse("--cookies", "/data/cookies.txt").cookies == "/data/cookies.txt"

    @pytest.mark.parametrize("extra, expected", [
        ([], None),
        (["--cookies"], BUNDLED_COOKIE_FILE),
        (["--cookies", "/data/cookies.txt"], "/data/cookies.txt"),
    ])
    def test_cookies_reach_muzlib(self, extra, expected):
        argv = ["--link", LINK, "--non_interactive", "-l", "/tmp/lib", *extra]
        with patch("sys.argv", ["muzlib", *argv]), \
                patch("muzlib.cli.logging_utils"), \
                patch("muzlib.cli.Muzlib") as muzlib_class, \
                patch("muzlib.cli.resolve_link", return_value=None):
            cli.main()
        assert muzlib_class.call_args.kwargs["cookie_file"] == expected


class TestResolveLink:
    result = {"title": "Daft Punk - Get Lucky"}

    def test_command_line_link_non_interactive(self):
        ml = MagicMock()
        ml.resolve_link.return_value = (SearchType.SONG, self.result)

        assert cli.resolve_link(ml, MagicMock(), LINK, True) == (SearchType.SONG, self.result)
        ml.resolve_link.assert_called_once_with(LINK)

    def test_invalid_command_line_link_exits_with_error(self):
        ml = MagicMock()
        ml.resolve_link.side_effect = LinkError("Not a YouTube Music link")
        console = MagicMock()

        with pytest.raises(SystemExit) as exit_info:
            cli.resolve_link(ml, console, "https://example.com", True)
        assert exit_info.value.code == 1
        console.print.assert_called_with("[red]Not a YouTube Music link[/red]")

    @patch("muzlib.cli.questionary")
    def test_interactive_asks_again_after_an_invalid_link(self, questionary):
        questionary.text.return_value.ask.side_effect = ["https://example.com", LINK]
        questionary.confirm.return_value.ask.return_value = True
        ml = MagicMock()
        ml.resolve_link.side_effect = [LinkError("Not a YouTube Music link"), (SearchType.SONG, self.result)]

        assert cli.resolve_link(ml, MagicMock(), "", False) == (SearchType.SONG, self.result)
        assert ml.resolve_link.call_count == 2

    @patch("muzlib.cli.questionary")
    def test_interactive_cancel(self, questionary):
        questionary.text.return_value.ask.return_value = None  # Ctrl+C

        assert cli.resolve_link(MagicMock(), MagicMock(), "", False) is None

    @patch("muzlib.cli.questionary")
    def test_declining_a_command_line_link_cancels(self, questionary):
        questionary.confirm.return_value.ask.return_value = False
        ml = MagicMock()
        ml.resolve_link.return_value = (SearchType.SONG, self.result)

        assert cli.resolve_link(ml, MagicMock(), LINK, False) is None
