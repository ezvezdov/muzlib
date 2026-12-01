# Muzlib

Muzlib is a Python script that allows you to create your own music library.
Music is downloaded from YouTube, and music tags are constructed using data from YouTube, Lrclib, NetEase.

🖥️🖱️ For GUI install [muzlib-desktop](https://github.com/ezvezdov/muzlib-desktop)

# Instalation

## Arch Linux \[AUR\]
You can install `python-muzlib` from AUR using your favorite AUR helper, for example:
```bash
yay -S python-muzlib
```

## From PyPI
Ensure that you have installed [FFmpeg](https://ffmpeg.org/download.html).

### Using [uv](https://github.com/astral-sh/uv)

You can run muzlib without installation directly from the command line using `uvx`, which will handle dependencies and virtual environments for you:
```bash
uvx --from muzlib muzlib-cli
```

### Using pip

You can install muzlib using pip in a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install muzlib
```

# Usage
 
Muzlib can be run directly from the command line. When launched without arguments, it starts an interactive prompt guiding you through the download process. You can also pass arguments to skip prompts entirely.
 
```
muzlib-cli [-h] [-l LIBRARY_PATH] [-a {m4a,opus,mp3}] [-d {album,artist,song}]
        [--artist ARTIST] [--album ALBUM] [--song SONG] [--link LINK]
        [--cookies [FILE]] [--non_interactive]
```
 
## Arguments
 
| Argument | Short | Description |
|---|---|---|
| `--help` | `-h` | Show help message and exit. |
| `--library_path PATH` | `-l` | Root directory to save downloaded music. Defaults to your OS standard Music folder. |
| `--audio_format FORMAT` | `-a` | Target audio format (`opus`, `m4a` or `mp3`). Defaults to `opus`. |
| `--download_type {album,artist,song}` | `-d` | Scope of the download: `artist` (full discography), `album` (specific release), or `song` (single track). |
| `--artist ARTIST` | | Target artist's name. Highly recommended for all download types to ensure accurate search results. |
| `--album ALBUM` | | Target album's title. Use alongside `--artist` when `--download_type` is `album`. |
| `--song SONG` | | Target song's title. Use alongside `--artist` when `--download_type` is `song`. |
| `--link LINK` | | Download what a YouTube Music or YouTube link points to: a song, an album or an artist. Replaces `--download_type`, `--artist`, `--album` and `--song`. Playlists aren't supported yet. |
| `--cookies [FILE]` | | Download with cookies: the ones bundled with muzlib, or your own Netscape-format cookies `FILE`. Off by default, since YouTube currently refuses downloads made with cookies. |
| `--non_interactive` | | Bypass all user prompts and automatically download the top search result. Requires `--download_type` or `--link` to be set. |
 
## Examples
 
### Interactive mode
launches a menu to guide you through the download
```bash
muzlib-cli
```
![Example of usage ](assets/usage.gif)
 
### Download an artist's full discography non-interactively
```bash
muzlib-cli -d artist --artist "Ludwig Göransson" --non_interactive
```
 
### Download a specific album
```bash
muzlib-cli -d album --artist "Ludwig Göransson" --album "Oppenheimer" --non_interactive
```
 
### Download a single song into a custom library folder
```bash
muzlib-cli -l ~/Music -d song --artist "Ludwig Göransson" --song "Can You Hear The Music" -a opus --non_interactive
```
 
### Download by link
Works with links to a song, an album or an artist. A link to a music video downloads the matching album track.
```bash
muzlib-cli --link "https://music.youtube.com/watch?v=VIDEO_ID" --non_interactive
```

> [!NOTE]
> `--non_interactive` requires `--download_type` or `--link` to be specified, otherwise muzlib will exit with an error. `--link` can't be combined with `--download_type`, `--artist`, `--album` or `--song`.
 
## Available classes
 
There is only one (for now) class that can be used:
1. `Muzlib(library_path: str, audio_format="opus", skip_downloaded=False)`: library class that uses YouTube Music metadata

## Available methods
### Backup library
`Muzlib.backup_library() -> str`

This function creates backup of library (even with user-changed tags).
Creates file `.muzlib/muzlib_backup_***.json` and returns path to it.


### Restore library
This function downloads track and set metadata from bacup file.

`Muzlib.backup_library(backup_filepath: str)`
+ `backup_filepath`: path of the file created by `Muzlib.backup_library()`.


# Troubleshooting

> [!WARNING]
> If you encounter issues with yt-dlp, try downloading with cookies using `--cookies`, or pass your own cookies file with `--cookies FILE` as described at [this guide](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp).