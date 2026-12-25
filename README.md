# Facebook Messenger Music YouTube Link Parser

This repo is capable of extracting YouTube links from the JSON of a messenger chat
(available by downloading all your Facebook messenger data). It then searches the links for
author, title, and emoji reactions in order to produce a database of recommendations
searchable by person reacting, and the reaction.

## Instructions

The best way to run this repository is with [`uv`](https://docs.astral.sh/uv/).

1. Install `uv` (see the [installation docs](https://docs.astral.sh/uv/getting-started/installation/)).
2. Enter the root directory of the project and run `uv sync`. This installs Python 3.15
   (if needed) and all dependencies, including the `deno` JavaScript runtime that `yt-dlp`
   needs for YouTube.
3. Run `uv run parse path/to/messenger.json` in the root directory. This finds the YouTube links
   in the chat, looks up their titles, and keeps everything in `cache/processed.json`. Rerunning it
   only looks up links that don't have a title yet. Pass `--skip-titles` to update the links and
   reactions without looking up any titles.
4. Run `uv run analyze` with flags for the CSVs you want, which are written into `output`:
   * `--unlistened`: for each person, `output/unlistened/<their_name>.csv` lists the songs with
     titles that they haven't reacted to (excluding their own), newest first.
   * `--reactions`: for each person, `output/reactions/<their_name>.csv` lists the songs they
     reacted to with a heart, thumbs up, or laugh, sorted by reaction and then newest first.
   * `--playlist`: `output/summary.csv` lists every song with a title, oldest first.
   * `--package`: without reading the cache, gathers each person's CSVs from the other
     directories in `output` into `output/packaged/<their_name>/`, e.g.
     `output/unlistened/aya_jishi.csv` becomes `output/packaged/aya_jishi/unlistened.csv`.
     `output/packaged` is wiped first. Combined with other flags, it runs last, so it packages
     what they just wrote.

The `ffmpeg` binary is not needed, because this project only fetches video metadata. `yt-dlp`
needs `ffmpeg` only to download or post-process media. If you extend the project to do that,
install `ffmpeg` with your system package manager.
