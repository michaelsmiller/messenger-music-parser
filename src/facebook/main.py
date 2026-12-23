#!/usr/bin/env python

import json
from yt_dlp import YoutubeDL
from yt_dlp.utils import ExtractorError, DownloadError
from loguru import logger
from argparse import ArgumentParser
from typing import Any, Optional
from dataclasses import dataclass, field as dataclass_field, asdict
import re
from enum import StrEnum, auto, IntEnum
from argparse import ArgumentParser
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from datetime import timedelta
from collections.abc import Callable
import html
import requests

class Reaction(IntEnum):
    LAUGH = 0
    UPTHUMB = 1
    HEART = 2
    DOWNTHUMB = -1
    ANGRY = -2

EMOJI_TO_REACTION = {
    b'\xe2\x9d\xa4'    : Reaction.HEART, # Heart
    b'\xf0\x9f\x98\x8d': Reaction.HEART, # Heart Eyes
    b'\xf0\x9f\x91\x8d': Reaction.UPTHUMB,
    b'\xf0\x9f\x98\x86': Reaction.LAUGH,
    b'\xf0\x9f\x91\x8e': Reaction.DOWNTHUMB,
    b'\xf0\x9f\x98\xa0': Reaction.ANGRY,
}

class TitleSource(StrEnum):
    YOUTUBE = auto()
    # Archives, found through findyoutubevideo
    FILMOT = auto()
    WAYBACK_MACHINE = auto()

@dataclass(kw_only=True)
class Recommendation:
    sender: str
    timestamp: int
    message: str

    original_url: str
    url: str
    video_id: Optional[str]
    playlist_id: Optional[str]

    # Added after instantiation
    reactions: dict[str, Reaction] = dataclass_field(default_factory=dict)
    title: Optional[str] = None
    title_source: Optional[TitleSource] = None
    # Why YouTube couldn't give the title, if it couldn't
    reason: Optional[str] = None

    def __post_init__(self):
        if not self.title:
            # Older versions cached failed lookups as an empty title instead of None
            self.title = None
            self.title_source = None
        elif self.title_source is None:
            # Titles cached before `title_source` existed all came from YouTube, since there were no
            # fallbacks then
            self.title_source = TitleSource.YOUTUBE
        else:
            # The cache stores the enum as its string value
            self.title_source = TitleSource(self.title_source)

LINK_REGEXES = (
    re.compile(R'((https?://)?(www\.)?youtube.com/(watch\?&?(\w+=\S+)*v=)?(?P<id>[\w-]{11})\S*)'),
    re.compile(R'((https?://)?(www\.)?youtu.be/(?P<id>[\w-]{11})\S*)'),
    re.compile(R'((https?://)?(www\.)?youtube.com/(playlist\?(\w+=\S+)*list=)?(?P<playlist_id>[\w-]{34})\S*)'),
)

class Throttle:
    """Makes `wait` return at most once every `interval` seconds"""
    def __init__(self, interval: float):
        self.interval = interval
        self.next_time = 0.0

    def wait(self):
        time.sleep(max(0.0, self.next_time - time.monotonic()))
        self.next_time = time.monotonic() + self.interval

def fetch(url: str) -> requests.Response:
    response = requests.get(url, headers={"User-Agent": "music-parser/0.1"}, timeout=120)
    response.raise_for_status()
    return response

def title_from_findyoutubevideo(video_id: str) -> Optional[tuple[str, TitleSource]]:
    """
    Looks the video up on https://findyoutubevideo.thetechrobo.ca, which checks about a dozen
    archives at once. Its API only returns links to what it found, but `includeRaw` adds each
    archive's raw response, and Filmot's includes the title. Failing that, reads the title from the
    Wayback Machine snapshot of the watch page, if it found one.
    """
    response = fetch(f"https://findyoutubevideo.thetechrobo.ca/api/v5/{video_id}?includeRaw=true").json()
    services = {service["classname"]: service for service in response["keys"]}

    filmot = services.get("Filmot")
    if filmot and filmot["archived"]:
        for video in filmot.get("rawraw") or []:
            if video.get("title"):
                return video["title"], TitleSource.FILMOT

    wayback = services.get("WaybackMachine")
    if wayback and wayback["archived"]:
        for link in wayback["available"]:
            # `id_` requests the page as it was archived, without the Wayback Machine's banner and rewriting
            url = re.sub(r"^(https://web\.archive\.org/web/\d+)/", r"\1id_/", link["url"])
            # YouTube pages are UTF-8, but `.text` would guess Latin-1 if the archived headers don't say
            page = fetch(url).content.decode("utf-8", errors="replace")
            # Snapshots taken after the video went down have an empty title
            if m := re.search(r'<meta name="title" content="([^"]+)"', page):
                return html.unescape(m[1]), TitleSource.WAYBACK_MACHINE
    return None

@dataclass
class Fallback:
    name: str
    # Takes a video ID and returns its title and where it came from, or None if it found no title
    get_title: Callable[[str], Optional[tuple[str, TitleSource]]]
    throttle: Throttle

# Tried in order when YouTube gives no title for a video
FALLBACKS = (
    # findyoutubevideo publishes no rate limit (its docs only say to get in touch if you hit one),
    # so stay at 300 requests/hour
    Fallback("findyoutubevideo", title_from_findyoutubevideo, Throttle(12.0)),
)

def read_recommendations(path: Path) -> list[Recommendation]:
    if not path.exists():
        logger.warning(f"Attempted to parse nonexistent file {path}. Skipping...")
        return []

    with path.open() as f:
        s = f.read()
    data = json.loads(s)
    logger.debug(f"Reading {len(data)} recommendations from file {path}")
    assert isinstance(data, list)
    recommendations = [Recommendation(**params) for params in data]
    return recommendations

def write_recommendations(recommendations: list[Recommendation], path: Path):
    recommendations_string = json.dumps([asdict(rec) for rec in recommendations], indent=2)
    logger.debug(f"Writing {len(recommendations)} recommendations to file {path}")
    with path.open('w') as f:
        f.write(recommendations_string)

def main(messenger_filepath: Optional[str], ignore_cache: bool = False):
    CACHE_FILEPATH = Path("cache/processed.json")
    recommendations: list[Recommendation] = []
    if ignore_cache:
        logger.info(f"Ignoring the cache: every link will be queried, and {CACHE_FILEPATH} will be overwritten")
    else:
        logger.debug(f"Reading in from cache at {CACHE_FILEPATH}")
        recommendations = read_recommendations(CACHE_FILEPATH)
        n_titled = sum(r.title is not None for r in recommendations)
        logger.info(f"Loaded {len(recommendations)} links from the cache "
                    f"({n_titled} with titles, {len(recommendations) - n_titled} without)")

    # Collect the cached links' keys first, so the messenger file only adds links that aren't cached
    unique_keys = set()
    for r in recommendations:
        key = r.video_id or r.playlist_id
        assert key is not None
        unique_keys.add(key)

    if messenger_filepath is not None:
        with open(messenger_filepath) as f:
            s = f.read()
        data = json.loads(s)
        messages = data["messages"]
        n_known = 0
        n_new = 0
        for message in messages:
            r = parse_message(message)
            if r is None:
                continue
            key = r.video_id or r.playlist_id
            if key in unique_keys:
                n_known += 1
                continue
            unique_keys.add(key)
            recommendations.append(r)
            n_new += 1
        logger.info(f"Added {n_new} new links from {messenger_filepath}, "
                    f"skipping {n_known} already in the cache or repeated in the chat")

    recommendations = sorted(recommendations, key=lambda r: r.timestamp)

    # Extract the titles from the links

    # YouTube rate-limits guest sessions to ~300 videos/hour (~1000 webpage/player requests/hour)
    # and blocks the session for up to an hour when that is exceeded. See
    # https://github.com/yt-dlp/yt-dlp/wiki/Extractors#this-content-isnt-available-try-again-later
    # yt-dlp's `-t sleep` preset only sleeps before downloads, and we never download, so we pace the
    # videos ourselves. One every 15 seconds is 240 videos/hour, a fifth under the limit.
    SECONDS_BETWEEN_VIDEOS = 15.0

    # With `ignore_no_formats_error`, yt-dlp reports why a video can't be played (private, removed,
    # region-blocked, rate-limited, ...) as a warning instead of raising, and still returns whatever
    # metadata it found. That gets titles for videos that exist but can't be played here, but it
    # means the reason only shows up in the warnings, so collect them for each video.
    video_warnings: list[str] = []
    def warning(message: str):
        video_warnings.append(message)
        logger.warning(message)

    youtube_options = {
        "dump_single_json": True,
        "simulate": True,
        "logger": SimpleNamespace(debug=logger.debug, info=logger.info, warning=warning, error=logger.error),
        # Matches `-t sleep`: spaces out the several requests yt-dlp makes for each video
        "sleep_interval_requests": 0.75,
        "ignore_no_formats_error": True,
    }
    n_untitled = sum(r.title is None for r in recommendations)
    logger.info(f"Querying YouTube for the {n_untitled} links without titles, skipping the "
                f"{len(recommendations) - n_untitled} that have them. At {SECONDS_BETWEEN_VIDEOS:g} seconds "
                f"per link, this takes about {timedelta(seconds=round(n_untitled * SECONDS_BETWEEN_VIDEOS))} (h:mm:ss), "
                f"plus time for fallbacks on links YouTube can't give a title for")
    n_queried = 0
    youtube_throttle = Throttle(SECONDS_BETWEEN_VIDEOS)
    with YoutubeDL(youtube_options) as youtube:
        for i, recommendation in enumerate(recommendations):
            if recommendation.title is not None:
                logger.debug(f"Skipping {recommendation.title}")
                continue
            youtube_throttle.wait()
            n_queried += 1
            logger.info(f"[{n_queried}/{n_untitled}] Getting link info: {recommendation.url}")
            video_warnings.clear()
            try:
                youtube_info = youtube.extract_info(recommendation.url, download=False, process=False)
                # For unavailable videos, yt-dlp falls back to the watch page's `<meta name="title">`,
                # which is empty, so treat an empty title as no title
                title = youtube_info.get("title") or None
                reason = None if title else ("\n".join(video_warnings) or "yt-dlp found no title")
            except (ExtractorError, DownloadError) as e:
                title = None
                reason = str(e)

            # YouTube's own rate-limit message, which yt-dlp passes through. Don't record it as the
            # reason, since it says nothing about the video.
            if reason is not None and "try again later" in reason:
                logger.error("YouTube has rate-limited this session for up to an hour. "
                             "Stopping; rerun later to resume from the cache.")
                break

            title_source = TitleSource.YOUTUBE if title else None
            # The fallbacks look videos up by ID, so they can't help with playlists
            if title is None and recommendation.video_id is not None:
                for fallback in FALLBACKS:
                    logger.info(f"YouTube gave no title; trying {fallback.name}")
                    fallback.throttle.wait()
                    try:
                        result = fallback.get_title(recommendation.video_id)
                    except Exception as e:
                        logger.warning(f"{fallback.name} failed: {e!r}")
                        continue
                    if result is not None:
                        title, title_source = result
                        logger.info(f"Found title via {fallback.name} ({title_source}): {title}")
                        break
            if title is None:
                logger.warning(f"Could not get title for {recommendation.url}")
            recommendation.title = title
            recommendation.title_source = title_source
            recommendation.reason = reason

            if i > 0 and i % 100 == 0:
                write_recommendations(recommendations, CACHE_FILEPATH)
    write_recommendations(recommendations, CACHE_FILEPATH)


def decode(s: str, encoding: str="utf-8") -> str:
    return s.encode("latin-1").decode(encoding)


def parse_message(message: dict[str, Any]) -> Recommendation:
    if "content" not in message:
        return None
    content = decode(message["content"])

    # Filter out messages that don't have youtube links
    if "youtube.com" not in content and "youtu.be" not in content:
        return None
    # We just ignore links that are URLsafe, because this means they're nested
    # in another link and I don't need to deal with that
    if r"youtu.be%2F" in content:
        return None

    regex_matches = []
    for regex in LINK_REGEXES:
        matches = [m for m in re.finditer(regex, content) if m]
        regex_matches.extend(matches)

    if not regex_matches:
        logger.warning(f"No youtube links found in message: {content}")
        return None
    if len(regex_matches) > 1:
        n = len(regex_matches)
        urls = [m[0] for m in regex_matches]
        # logger.warning(f"{n} URLs in message.\nURLs: {urls}\nFull message: {content}")
        return None

    # Parse youtube link
    m = regex_matches[0]
    full_url = m[0]
    if "id" in m.groupdict():
        video_id = m["id"]
        playlist_id = None
        assert len(video_id) == 11
        url = f"https://youtu.be/{video_id}"
    else:
        playlist_id = m["playlist_id"]
        video_id = None
        assert len(playlist_id) == 34
        url = f"https://www.youtube.com/playlist?list={playlist_id}"

    recommendation = Recommendation(
        sender=message["sender_name"],
        timestamp=message["timestamp_ms"],
        message=content,
        original_url=full_url,
        url=url,
        video_id = video_id,
        playlist_id = playlist_id,
    )

    for reaction_data in message.get("reactions", []):
        actor = reaction_data["actor"]
        emoji_bytes = reaction_data["reaction"].encode("latin1")

        reaction = EMOJI_TO_REACTION.get(emoji_bytes, None)
        if reaction is None:
            emoji_utf8 = emoji_bytes.decode("utf-8")
            logger.debug(f"Ignoring {emoji_bytes} ({emoji_utf8})")
            continue
        recommendation.reactions[actor] = reaction
    return recommendation


def cli():
    parser = ArgumentParser()
    parser.add_argument("--ignore-cache", default=False, action="store_true", help="Ignore existing cache file")
    parser.add_argument("--verbose", '-v', default=False, action="store_true")
    parser.add_argument("filepath", nargs="?", default=None, help="The filepath of the Messenger JSON")
    args = parser.parse_args()

    log_level = "DEBUG" if args.verbose else "INFO"
    logger.remove()
    logger.add(sys.stderr, format="<b><cyan>{time:YYYY-MM-DD HH:mm:ss!UTC}</cyan> <white>{level: <8}</> {message}</b>", level=log_level)

    main(args.filepath, ignore_cache=args.ignore_cache)


if __name__ == "__main__":
    cli()
