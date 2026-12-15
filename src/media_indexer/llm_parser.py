"""LLM-based song/movie/artist metadata parser.

This module replaces the ad-hoc `llm-based.py` script with a reusable parser
that supports multiple LLM providers (Ollama, llama.cpp, ...). It:

  1. Looks up a file name in `llm_parsed_metadata` first — if it's already
     been parsed, that cached row is returned and no LLM call is made.
  2. Otherwise calls the configured LLM model (via the multi-provider pool
     in `media_indexer.llms`) to extract structured metadata, then writes
     the result back to `llm_parsed_metadata` so every future lookup for
     that file name — from any mount, from the duplicate detector, or from
     another run of this script — is a cache hit.
  3. Pauses automatically (rather than erroring out) if no LLM endpoint is
     reachable, and resumes as soon as one comes back.

It can be imported (`parse_and_cache_title(...)`) by the duplicate detector
or the background job runner, or run directly as a CLI to independently
backfill the cache for a list of titles or for whatever the database reports
as unparsed:

    python -m media_indexer.llm_parser --mount songs --limit 500
    python -m media_indexer.llm_parser --input titles.txt --output out.md
"""
import argparse
import json
import logging
import os
import sys
import threading
import time
from typing import List, Optional

from pydantic import BaseModel, Field

from media_indexer.config import settings
from media_indexer.database import mysql_db_instance
from media_indexer.llms import OllamaLLMClient, llm_provider_pool

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Target schema
# ---------------------------------------------------------------------------
class TrackMetadata(BaseModel):
    song_title: str = Field(
        description="Title of the song or track name stripped of quality noise"
    )
    movie_or_album: Optional[str] = Field(
        default=None,
        description="Name of the movie, film, or album if present. Set to null if non-existent or if it matches artist names.",
    )
    artists: List[str] = Field(
        default_factory=list,
        description="A single list containing all singers, actors, dancers, and music directors. Do NOT repeat the movie_or_album title here.",
    )


PROMPT_TEMPLATE = """Extract entity metadata from this YouTube video title string:
"{title}"

Rules:
1. 'song_title': Primary track or song name.
2. 'movie_or_album': The movie or album name if explicitly present.
3. 'artists': Put ALL singers, actors, dancers, and composers into this single array.
4. CRITICAL: Do NOT place the movie/album title inside the 'artists' list."""


class ParserPaused(Exception):
    """Raised internally when a caller-supplied should_stop() aborts a wait."""


class LLMParseFailed(Exception):
    """Raised when an LLM endpoint answered but its response couldn't be
    turned into valid metadata (e.g. malformed JSON, schema mismatch) --
    a problem with this file's title, not with the endpoint."""


class LLMEndpointUnavailable(Exception):
    """Raised when the actual LLM call failed -- connectivity/HTTP issue.
    The pool already marks that endpoint unhealthy internally; this tells
    the caller the failure wasn't the file's fault so it's worth retrying."""


# ---------------------------------------------------------------------------
# Core parse-with-cache
# ---------------------------------------------------------------------------
def parse_and_cache_title(
    file_name: str,
    full_path: str = "",
    client: Optional[OllamaLLMClient] = None,
    force_reparse: bool = False,
    on_waiting_for_ollama=None,
    should_stop=None,
) -> dict:
    """Returns a dict with song_title/movie_or_album/artists for `file_name`,
    reusing the cached row in `llm_parsed_metadata` whenever possible.

    Sends each file to one healthy LLM endpoint. Concurrent job workers
    distribute different files across the available endpoints. If all
    providers are unreachable, this call blocks until one becomes available
    again, unless `should_stop` returns True first — in which case it raises
    `ParserPaused`.

    Returns:
        dict with song_title, movie_or_album, artists, cached bool, and
        optionally provider_used (the label of the winning provider/endpoint).
    """
    if not force_reparse:
        cached = mysql_db_instance.get_llm_metadata(file_name)
        if cached:
            return {
                "song_title": cached.get("song_title"),
                "movie_or_album": cached.get("movie_or_album"),
                "artists": cached.get("artists", []),
                "cached": True,
            }

    client = client or OllamaLLMClient()

    became_available = client.wait_until_available(should_stop=should_stop, on_waiting=on_waiting_for_ollama)
    if not became_available:
        raise ParserPaused(f"Stopped waiting for LLM while parsing '{file_name}'")

    title_for_prompt = os.path.splitext(os.path.basename(file_name))[0]
    prompt = PROMPT_TEMPLATE.format(title=title_for_prompt)

    try:
        # chat() now returns (content, provider_label) tuple
        result_chat = client.chat(
            messages=[{"role": "user", "content": prompt}],
            format=TrackMetadata.model_json_schema(),
            options={"temperature": 0},
            timeout=60,
            file_name=file_name,
        )
        # Handle both tuple return (new) and string return (backward compat)
        if isinstance(result_chat, tuple) and len(result_chat) == 2:
            content, provider_label = result_chat
        else:
            content = result_chat
            provider_label = ""
    except Exception as e:
        raise LLMEndpointUnavailable(f"LLM call failed while parsing '{file_name}': {e}") from e

    try:
        parsed = TrackMetadata.model_validate_json(content)
        result = parsed.model_dump()
    except Exception as e:
        logger.error(f"LLM parse failed for '{file_name[:60]}': {e}")
        raise LLMParseFailed(f"Could not parse metadata for '{file_name}': {e}") from e

    # Extract model name and endpoint info from provider_label
    # e.g. "ollama/http://host:11434(gemma4:e2b)" -> model="gemma4:e2b"
    model_used = ""
    source_endpoint = ""
    if provider_label:
        # Extract model from the (model) suffix
        if "(" in provider_label and ")" in provider_label:
            model_used = provider_label[provider_label.rfind("(")+1:provider_label.rfind(")")]
        # Extract endpoint URL from between / and (
        slash_idx = provider_label.find("/")
        paren_idx = provider_label.rfind("(")
        if slash_idx >= 0 and paren_idx > slash_idx:
            source_endpoint = provider_label[slash_idx+1:paren_idx]

    mysql_db_instance.upsert_llm_metadata(
        file_name=file_name,
        full_path=full_path,
        song_title=result["song_title"],
        movie_or_album=result.get("movie_or_album"),
        artists=result.get("artists", []),
        model_name=model_used,
        source_endpoint=source_endpoint,
    )
    result["cached"] = False
    if provider_label:
        result["provider_used"] = provider_label
    return result


# ---------------------------------------------------------------------------
# Standalone CLI
# ---------------------------------------------------------------------------
def _iter_titles_from_db(mount: Optional[str], limit: Optional[int]):
    batch_size = settings.jobs.llm_parsing.batch_size
    after = None
    fetched = 0
    while True:
        remaining = batch_size if limit is None else min(batch_size, limit - fetched)
        if remaining <= 0:
            return
        rows = mysql_db_instance.get_files_needing_llm_parse(mount=mount, limit=remaining, after_file_name=after)
        if not rows:
            return
        for row in rows:
            yield row["file_name"], row.get("file_path", "")
            fetched += 1
        after = rows[-1]["file_name"]


def main():
    parser = argparse.ArgumentParser(
        description="Parse song/movie/artist metadata with a local LLM, caching results in MySQL for reuse."
    )
    parser.add_argument("--input", help="Text file of titles (one per line) to parse")
    parser.add_argument("--output", help="Markdown output file; only used with --input")
    parser.add_argument("--mount", help="Only pull unparsed files from this mount")
    parser.add_argument("--limit", type=int, default=None, help="Max number of files to process")
    parser.add_argument("--force", action="store_true", help="Re-parse even if a cached row exists")
    parser.add_argument("--model", default=None, help="LLM model to use (default: config)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    client = OllamaLLMClient()  # each provider uses its own configured model

    def on_waiting():
        logger.warning("No LLM endpoint reachable — pausing parse run until one recovers...")

    if args.input:
        if not os.path.exists(args.input):
            print(f"Error: Input file '{args.input}' not found.")
            sys.exit(1)
        with open(args.input, "r", encoding="utf-8") as f:
            titles = [line.strip() for line in f if line.strip()]
        source = ((t, "") for t in titles)
        total_hint = len(titles)
    else:
        source = _iter_titles_from_db(args.mount, args.limit)
        total_hint = mysql_db_instance.count_files_needing_llm_parse(args.mount)

    logger.info(f"Starting LLM parse run (~{total_hint} candidate items, providers: {list(settings.llm.providers.keys())})")

    results = []
    processed = 0
    cached_hits = 0
    failed = 0
    for file_name, full_path in source:
        try:
            record = parse_and_cache_title(
                file_name, full_path, client=client, force_reparse=args.force,
                on_waiting_for_ollama=on_waiting, should_stop=None,
            )
        except ParserPaused:
            logger.error("No LLM endpoint became available; stopping run.")
            break
        except LLMEndpointUnavailable as e:
            failed += 1
            logger.warning(f"{e} (endpoint issue, not this title -- rerun to retry)")
            continue
        except LLMParseFailed as e:
            failed += 1
            logger.warning(f"{e} (left uncached; rerun to retry)")
            continue
        if record.get("cached"):
            cached_hits += 1
        artists_str = ", ".join(record["artists"]) if record.get("artists") else "N/A"
        movie_str = record.get("movie_or_album") or "N/A"
        provider_info = record.get("provider_used", "")
        results.append({"File": file_name, "Song Title": record["song_title"],
                         "Movie / Album": movie_str, "Artists": artists_str,
                         "Provider": provider_info})
        processed += 1
        if processed % 25 == 0:
            logger.info(f"Processed {processed}/{total_hint} ({cached_hits} cache hits)")

    logger.info(f"Done: {processed} processed, {cached_hits} served from cache, "
                f"{processed - cached_hits} newly parsed by the LLM, {failed} failed.")

    if args.input:
        try:
            import pandas as pd
            df = pd.DataFrame(results)
            markdown_table = df.to_markdown(index=False)
        except ImportError:
            markdown_table = "\n".join(json.dumps(r) for r in results)

        output_file = args.output or f"{os.path.splitext(args.input)[0]}.md"
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(f"# Parsed Metadata (`{os.path.basename(args.input)}`)\n\n")
            f.write(f"**Total Items:** {len(results)}\n\n")
            f.write(markdown_table)
        print(f"Output saved to: {output_file}")


if __name__ == "__main__":
    main()
