import json
import sys
from dataclasses import dataclass, field as dataclass_field, asdict
from enum import StrEnum, auto, IntEnum
from pathlib import Path
from typing import Optional

from loguru import logger

CACHE_FILEPATH = Path("cache/processed.json")

class Reaction(IntEnum):
    LAUGH = 0
    UPTHUMB = 1
    HEART = 2
    DOWNTHUMB = -1
    ANGRY = -2
    # Any emoji not in `parse.EMOJI_TO_REACTION`. Its sentiment is unknown, so its value is far
    # outside the scale above.
    OTHER = 99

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
        # The cache stores enums as their values
        self.reactions = {actor: Reaction(reaction) for actor, reaction in self.reactions.items()}
        if not self.title:
            # Older versions cached failed lookups as an empty title instead of None
            self.title = None
            self.title_source = None
        elif self.title_source is None:
            # Titles cached before `title_source` existed all came from YouTube, since there were no
            # fallbacks then
            self.title_source = TitleSource.YOUTUBE
        else:
            self.title_source = TitleSource(self.title_source)

    @property
    def key(self) -> str:
        """Identifies the video or playlist, however the link to it was written"""
        key = self.video_id or self.playlist_id
        assert key is not None
        return key

def read_recommendations(path: Path) -> list[Recommendation]:
    with path.open() as f:
        data = json.load(f)
    logger.debug(f"Reading {len(data)} recommendations from file {path}")
    assert isinstance(data, list)
    return [Recommendation(**params) for params in data]

def write_recommendations(recommendations: list[Recommendation], path: Path):
    recommendations_string = json.dumps([asdict(rec) for rec in recommendations], indent=2)
    logger.debug(f"Writing {len(recommendations)} recommendations to file {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w') as f:
        f.write(recommendations_string)

def setup_logging(verbose: bool):
    logger.remove()
    logger.add(sys.stderr, format="<b><cyan>{time:YYYY-MM-DD HH:mm:ss!UTC}</cyan> <white>{level: <8}</> {message}</b>",
               level="DEBUG" if verbose else "INFO")
