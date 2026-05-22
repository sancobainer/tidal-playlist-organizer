import os
import click
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()
import library_db

console = Console()


@click.group()
def cli():
    """Tidal DJ Library Manager — organize your Tidal playlists for DJing."""
    library_db.init_db()


@cli.command()
def sync():
    """Pull all Tidal playlists and tracks into local DB."""
    from tidal_sync import get_session, sync_all
    session = get_session()
    sync_all(session)


@cli.command()
def analyze():
    """Run BPM, key, and energy analysis on unprocessed tracks."""
    from audio_analyzer import analyze_library
    analyze_library()


@cli.command()
@click.argument("tidal_id")
def show(tidal_id):
    """Show track metadata and cue points."""
    from cue_editor import show_track
    show_track(tidal_id)


@cli.command()
@click.argument("tidal_id")
@click.argument("timestamp")
@click.option("--label", "-l", default=None, help="Cue point label")
@click.option("--color", "-c", default="red", help="Color name or hex (e.g. red, #FF0000)")
@click.option("--type", "cue_type", default="hot_cue",
              type=click.Choice(["hot_cue", "loop_in", "loop_out", "fade_in", "fade_out"]))
@click.option("--number", "-n", default=None, type=int, help="Hot cue slot (0-7)")
def cue(tidal_id, timestamp, label, color, cue_type, number):
    """Add a cue point to a track. TIMESTAMP format: MM:SS or MM:SS.mmm"""
    from cue_editor import add_cue
    add_cue(tidal_id, timestamp, label, color, cue_type, number)


@cli.command()
@click.argument("tidal_id")
@click.argument("text")
def describe(tidal_id, text):
    """Set a personal description/note for a track."""
    from cue_editor import set_description
    set_description(tidal_id, text)


@cli.command()
@click.argument("tidal_id")
@click.argument("rating", type=int)
def rate(tidal_id, rating):
    """Rate a track 1-5."""
    from cue_editor import set_rating
    set_rating(tidal_id, rating)


@cli.command()
def enrich():
    """Fetch genre, producer, remixer and samples data from MusicBrainz."""
    from mb_enricher import enrich_library
    enrich_library()


@cli.command()
def export():
    """Export library to Rekordbox XML."""
    from exporter import export_rekordbox
    path = export_rekordbox()
    console.print(f"[green]Exported:[/green] {path}")


@cli.command()
def status():
    """Show library stats."""
    stats = library_db.get_library_stats()
    table = Table(show_header=False, box=None)
    table.add_column("Metric", style="bold")
    table.add_column("Value", style="cyan")
    table.add_row("Total tracks", str(stats["total_tracks"]))
    table.add_row("Analyzed tracks", str(stats["analyzed_tracks"]))
    table.add_row("Total playlists", str(stats["total_playlists"]))
    table.add_row("Total cue points", str(stats["total_cue_points"]))
    console.print(table)


if __name__ == "__main__":
    cli()
