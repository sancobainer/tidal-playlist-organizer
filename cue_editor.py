import library_db
from rich.console import Console
from rich.table import Table

console = Console()

CUE_COLORS = {
    "red": "#FF0000",
    "orange": "#FF8C00",
    "yellow": "#FFD700",
    "green": "#00FF00",
    "cyan": "#00FFFF",
    "blue": "#0000FF",
    "purple": "#8B00FF",
    "pink": "#FF69B4",
}


def _ms_to_timestamp(ms: int) -> str:
    total_seconds = ms // 1000
    minutes = total_seconds // 60
    seconds = total_seconds % 60
    millis = ms % 1000
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


def _timestamp_to_ms(timestamp: str) -> int:
    """Parse MM:SS.mmm or MM:SS into milliseconds."""
    try:
        if "." in timestamp:
            time_part, ms_part = timestamp.split(".")
        else:
            time_part, ms_part = timestamp, "0"
        parts = time_part.split(":")
        minutes = int(parts[0]) if len(parts) == 2 else 0
        seconds = int(parts[-1])
        return (minutes * 60 + seconds) * 1000 + int(ms_part[:3].ljust(3, "0"))
    except Exception:
        raise ValueError(f"Invalid timestamp format: '{timestamp}'. Use MM:SS or MM:SS.mmm")


def show_track(tidal_id: str):
    data = library_db.get_track_with_cues(tidal_id)
    if not data:
        console.print(f"[red]Track not found: {tidal_id}[/red]")
        return

    t = data["track"]
    console.print(f"\n[bold]{t['artist']} - {t['title']}[/bold]")
    if t["bpm"]:
        console.print(f"  BPM: [cyan]{t['bpm']}[/cyan]  Key: [cyan]{t['musical_key']}[/cyan]  "
                      f"Energy: [cyan]{t['energy']}[/cyan]  Loudness: [cyan]{t['loudness_lufs']} LUFS[/cyan]")
    if t["description"]:
        console.print(f"  Note: {t['description']}")

    cues = data["cue_points"]
    if not cues:
        console.print("  [dim]No cue points set.[/dim]")
        return

    table = Table(show_header=True, header_style="bold magenta")
    table.add_column("#", width=4)
    table.add_column("Time")
    table.add_column("Label")
    table.add_column("Type")
    table.add_column("Color", width=10)

    for cue in cues:
        table.add_row(
            str(cue["number"] if cue["number"] is not None else "-"),
            _ms_to_timestamp(cue["position_ms"]),
            cue["label"] or "",
            cue["cue_type"],
            cue["color"],
        )
    console.print(table)


def add_cue(tidal_id: str, timestamp: str, label: str = None,
            color: str = "red", cue_type: str = "hot_cue", number: int = None):
    position_ms = _timestamp_to_ms(timestamp)
    hex_color = CUE_COLORS.get(color.lower(), color)  # accept color name or hex
    library_db.add_cue_point(tidal_id, position_ms, label, hex_color, cue_type, number)
    console.print(f"[green]Cue added at {timestamp}[/green]" + (f" — {label}" if label else ""))


def set_description(tidal_id: str, description: str):
    import sqlite3
    from library_db import get_connection
    from datetime import datetime
    conn = get_connection()
    conn.execute(
        "UPDATE tracks SET description=?, updated_at=? WHERE tidal_id=?",
        (description, datetime.utcnow().isoformat(), tidal_id)
    )
    conn.commit()
    conn.close()
    console.print("[green]Description saved.[/green]")


def set_rating(tidal_id: str, rating: int):
    if not 1 <= rating <= 5:
        console.print("[red]Rating must be between 1 and 5.[/red]")
        return
    from library_db import get_connection
    from datetime import datetime
    conn = get_connection()
    conn.execute(
        "UPDATE tracks SET rating=?, updated_at=? WHERE tidal_id=?",
        (rating, datetime.utcnow().isoformat(), tidal_id)
    )
    conn.commit()
    conn.close()
    console.print(f"[green]Rating set to {rating}/5.[/green]")
