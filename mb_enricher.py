import time
import json
import threading
import musicbrainzngs
import library_db
from concurrent.futures import ThreadPoolExecutor, as_completed
from rich.console import Console
from rich.progress import Progress, track as progress_track

console = Console()

musicbrainzngs.set_useragent("tidal-dj-library", "1.0", "sandeep.cr007@gmail.com")

_WORKERS = 4          # concurrent MB requests
_REQUEST_DELAY = 0.25  # per-worker delay; 4 workers × 0.25s ≈ 1 req/sec total
_rate_lock = threading.Lock()

# Relationship types we care about (MB uses these exact strings)
_PRODUCER_TYPES  = {"producer", "co-producer", "executive producer"}
_REMIXER_TYPES   = {"remixer"}
_SAMPLE_TYPES    = {"samples material", "based on"}


def _fetch_recording(isrc: str) -> dict | None:
    """Return the MB recording for an ISRC with full relationship data."""
    try:
        # Step 1: ISRC → recording ID (no includes supported here)
        result = musicbrainzngs.get_recordings_by_isrc(isrc)
        recordings = result.get("isrc", {}).get("recording-list", [])
        if not recordings:
            return None
        recording_id = recordings[0]["id"]

        # Step 2: recording ID → full data with relationships and tags
        return musicbrainzngs.get_recording_by_id(
            recording_id,
            includes=["artist-rels", "recording-rels", "tags"],
        )["recording"]
    except musicbrainzngs.ResponseError:
        return None


def _extract(recording: dict) -> dict:
    """Pull genre, producers, remixers, sampled_tracks from a recording dict."""
    # Genre — MB stores these as tags with vote counts; take the top tag
    tags = recording.get("tag-list", [])
    genre = None
    if tags:
        best = max(tags, key=lambda t: int(t.get("count", 0)))
        genre = best.get("name")

    producers, remixers = [], []
    for rel in recording.get("artist-relation-list", []):
        rel_type = rel.get("type", "").lower()
        name = rel.get("artist", {}).get("name")
        if not name:
            continue
        if rel_type in _PRODUCER_TYPES:
            producers.append(name)
        elif rel_type in _REMIXER_TYPES:
            remixers.append(name)

    sampled_tracks = []
    for rel in recording.get("recording-relation-list", []):
        rel_type = rel.get("type", "").lower()
        if rel_type in _SAMPLE_TYPES:
            target = rel.get("recording", {})
            sampled_tracks.append({
                "mb_id":  target.get("id"),
                "title":  target.get("title"),
                "artist": target.get("artist-credit-phrase"),
            })

    return {
        "genre":          genre,
        "producers":      producers,
        "remixers":       remixers,
        "sampled_tracks": sampled_tracks,
    }


def enrich_library():
    pending = library_db.get_tracks_needing_enrichment()

    if not pending:
        console.print("[green]All tracks already enriched.[/green]")
        return

    console.print(f"[bold]Enriching {len(pending)} tracks from MusicBrainz...[/bold]\n")
    found = skipped = failed = 0

    for track in progress_track(pending, description="MusicBrainz"):
        tidal_id = track["tidal_id"]
        isrc     = track["isrc"]

        try:
            recording = _fetch_recording(isrc)
            if recording is None:
                # Mark as attempted so we don't retry on every run
                library_db.update_mb_enrichment(tidal_id)
                skipped += 1
            else:
                data = _extract(recording)
                library_db.update_mb_enrichment(
                    tidal_id,
                    mb_recording_id=recording.get("id"),
                    **data,
                )
                found += 1
        except Exception as e:
            console.print(f"  [red]Failed {track['artist']} - {track['title']}: {e}[/red]")
            failed += 1

        time.sleep(_REQUEST_DELAY)

    console.print(
        f"\n[green]Done.[/green] {found} enriched, {skipped} not in MusicBrainz, {failed} errors."
    )
