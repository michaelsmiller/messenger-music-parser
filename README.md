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
3. Run `uv run main` in the root directory to run the project.

The `ffmpeg` binary is not needed, because this project only fetches video metadata. `yt-dlp`
needs `ffmpeg` only to download or post-process media. If you extend the project to do that,
install `ffmpeg` with your system package manager.
