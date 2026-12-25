#!/usr/bin/env python

"""Writes CSVs into `output` about the recommendations in the cache that `parse` builds"""

import csv
import re
import shutil
from argparse import ArgumentParser
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from facebook.common import CACHE_FILEPATH, Reaction, Recommendation, read_recommendations, setup_logging

OUTPUT_DIRECTORY = Path("output")

def write_csv(path: Path, header: list[str], rows: list[list[Any]]):
    """Writes the CSV, unless there are no rows, in which case there's no file at all"""
    if not rows:
        # Remove any file left from an earlier run, which would now be out of date
        path.unlink(missing_ok=True)
        logger.info(f"No rows, so not writing {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    logger.info(f"Wrote {len(rows)} rows to {path}")

def write_csv_per_person(recommendations: list[Recommendation], directory_name: str, header: list[str],
                         rows_for: Callable[[str], list[list[Any]]]):
    """
    For each person in the chat (everyone who sent or reacted to a link), writes
    `output/<directory_name>/<their_name>.csv` with `header` and the rows `rows_for(person)` returns.
    People with no rows get no file.
    """
    people = {r.sender for r in recommendations} | {actor for r in recommendations for actor in r.reactions}
    for person in sorted(people):
        filename = f"{re.sub(r'\W+', '_', person.lower()).strip('_')}.csv"
        write_csv(OUTPUT_DIRECTORY / directory_name / filename, header, rows_for(person))

def format_date(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp / 1000).date().isoformat()

def cli():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=CACHE_FILEPATH,
                        help=f"The cache file that `parse` writes (default: {CACHE_FILEPATH})")
    parser.add_argument("--unlistened", default=False, action="store_true",
                        help="For each person, list the titled songs they haven't reacted to, newest first")
    parser.add_argument("--reactions", default=False, action="store_true",
                        help="For each person, list the songs they reacted to with a laugh, thumbs up, or heart, "
                             "by reaction and then newest first")
    parser.add_argument("--playlist", default=False, action="store_true",
                        help="List every song with a title in output/summary.csv, oldest first")
    parser.add_argument("--package", default=False, action="store_true",
                        help="Without reading the cache, gather each person's CSVs from the other directories in "
                             "output into output/packaged/<their_name>/, replacing what was there")
    parser.add_argument("--verbose", '-v', default=False, action="store_true")
    args = parser.parse_args()

    uses_cache = args.unlistened or args.reactions or args.playlist
    if not (uses_cache or args.package):
        parser.error("Nothing to write: pass any of --unlistened, --reactions, --playlist, and --package")
    if uses_cache and not args.cache.is_file():
        parser.error(f"No cache file at {args.cache}. Run `parse` to make one, or pass --cache")
    setup_logging(args.verbose)

    recommendations = read_recommendations(args.cache) if uses_cache else []

    if args.unlistened:
        # Songs someone sent themselves don't count as unlistened
        titled = sorted((r for r in recommendations if r.title is not None), key=lambda r: r.timestamp, reverse=True)
        write_csv_per_person(
            recommendations, "unlistened", ["Title", "Link", "Sender", "Original Link", "Date"],
            lambda person: [[r.title, r.url, r.sender, r.original_url, format_date(r.timestamp)]
                            for r in titled if r.sender != person and person not in r.reactions])

    if args.reactions:
        def reactions_for(person: str) -> list[list[Any]]:
            reacted = [r for r in recommendations
                       if r.reactions.get(person) in (Reaction.LAUGH, Reaction.UPTHUMB, Reaction.HEART)]
            reacted.sort(key=lambda r: (r.reactions[person], r.timestamp), reverse=True)
            return [[r.title, r.url, r.sender, format_date(r.timestamp), r.reactions[person].value]
                    for r in reacted]
        write_csv_per_person(recommendations, "reactions", ["Title", "Link", "Sender", "Date", "Reaction"],
                             reactions_for)

    if args.playlist:
        write_csv(OUTPUT_DIRECTORY / "summary.csv", ["Title", "Link", "Sender", "Date"],
                  [[r.title, r.url, r.sender, format_date(r.timestamp)]
                   for r in sorted(recommendations, key=lambda r: r.timestamp) if r.title is not None])

    # Runs after the other modes, so it packages what they just wrote
    if args.package:
        if not OUTPUT_DIRECTORY.is_dir():
            parser.error(f"Nothing to package: there is no {OUTPUT_DIRECTORY} directory yet")
        packaged = OUTPUT_DIRECTORY / "packaged"
        if packaged.exists():
            shutil.rmtree(packaged)
        n_files = 0
        for directory in sorted(OUTPUT_DIRECTORY.iterdir()):
            if not directory.is_dir() or directory == packaged:
                continue
            # <directory>/<person>.csv => packaged/<person>/<directory>.csv
            for path in sorted(directory.glob("*.csv")):
                destination = packaged / path.stem / f"{directory.name}.csv"
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
                n_files += 1
        n_people = sum(1 for _ in packaged.iterdir()) if packaged.exists() else 0
        logger.info(f"Packaged {n_files} files for {n_people} people into {packaged}")


if __name__ == "__main__":
    cli()
