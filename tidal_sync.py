import os
import json
import tidalapi
from rich.console import Console
from rich.progress import track as progress_track
import library_db

console = Console()


def _save_token(token_file: str, session: tidalapi.Session) -> None:
    data = {
        "token_type": session.token_type,
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "expiry_time": session.expiry_time.isoformat() if session.expiry_time else None,
    }
    with open(token_file, "w") as f:
        json.dump(data, f)


def _load_token(token_file: str, session: tidalapi.Session) -> bool:
    with open(token_file) as f:
        data = json.load(f)
    import datetime
    expiry = datetime.datetime.fromisoformat(data["expiry_time"]) if data.get("expiry_time") else None
    return session.load_oauth_session(
        token_type=data["token_type"],
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token"),
        expiry_time=expiry,
    )


def get_session():
    session = tidalapi.Session()
    token_file = os.getenv("TIDAL_TOKEN_FILE", "./tidal_token.json")

    if os.path.exists(token_file):
        try:
            if _load_token(token_file, session) and session.check_login():
                console.print("[green]Logged in using saved session[/green]")
                return session
        except Exception:
            pass

    # OAuth device flow — user visits a URL and approves
    console.print("[yellow]Starting Tidal OAuth login...[/yellow]")
    login, future = session.login_oauth()
    console.print(f"\nOpen this URL in your browser and log in:\n\n  [bold cyan]{login.verification_uri_complete}[/bold cyan]\n")
    future.result()  # blocks until user completes login

    _save_token(token_file, session)
    console.print("[green]Login successful. Session saved.[/green]")
    return session


def sync_all(session):
    console.print("[bold]Fetching playlists from Tidal...[/bold]")
    user = session.user
    playlists = user.playlists()

    console.print(f"Found [cyan]{len(playlists)}[/cyan] playlists\n")

    for playlist in playlists:
        console.print(f"  Syncing: [bold]{playlist.name}[/bold]")

        library_db.upsert_playlist(
            tidal_id=str(playlist.id),
            name=playlist.name,
            description=getattr(playlist, "description", None),
            track_count=playlist.num_tracks,
        )

        try:
            tracks = playlist.tracks()
        except Exception as e:
            console.print(f"  [red]Failed to fetch tracks: {e}[/red]")
            continue

        for position, track in enumerate(progress_track(tracks, description=f"  {playlist.name}")):
            try:
                artist_name = track.artist.name if track.artist else "Unknown"
                album_name = track.album.name if track.album else None
                cover_url = track.album.image(320) if track.album else None

                library_db.upsert_track(
                    tidal_id=str(track.id),
                    title=track.name,
                    artist=artist_name,
                    album=album_name,
                    isrc=getattr(track, "isrc", None),
                    duration_ms=int(track.duration * 1000) if track.duration else None,
                    tidal_url=f"https://tidal.com/browse/track/{track.id}",
                    cover_url=cover_url,
                )

                library_db.link_track_to_playlist(
                    playlist_tidal_id=str(playlist.id),
                    track_tidal_id=str(track.id),
                    position=position,
                )
            except Exception as e:
                console.print(f"  [red]Skipped track {getattr(track, 'id', '?')}: {e}[/red]")

    stats = library_db.get_library_stats()
    console.print(f"\n[green]Sync complete.[/green] {stats['total_tracks']} tracks across {stats['total_playlists']} playlists in local DB.")
