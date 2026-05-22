import sqlite3
import os
from datetime import datetime

DB_PATH = os.getenv("DB_PATH", "./library.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS tracks (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            tidal_id        TEXT UNIQUE NOT NULL,
            title           TEXT NOT NULL,
            artist          TEXT NOT NULL,
            album           TEXT,
            isrc            TEXT,
            duration_ms     INTEGER,
            tidal_url       TEXT,
            cover_url       TEXT,

            -- Audio analysis
            bpm             REAL,
            musical_key     TEXT,
            energy          REAL,
            loudness_lufs   REAL,
            analyzed_at     TEXT,

            -- MusicBrainz enrichment
            mb_recording_id TEXT,
            genre           TEXT,
            producers       TEXT,   -- JSON array
            remixers        TEXT,   -- JSON array
            sampled_tracks  TEXT,   -- JSON array of {title, artist, mb_id}
            mb_enriched_at  TEXT,

            -- Personal metadata
            description     TEXT,
            rating          INTEGER CHECK(rating BETWEEN 1 AND 5),
            tags            TEXT,   -- JSON array stored as text

            synced_at       TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS playlists (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            tidal_id        TEXT UNIQUE NOT NULL,
            name            TEXT NOT NULL,
            description     TEXT,
            track_count     INTEGER,
            synced_at       TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS playlist_tracks (
            playlist_id     INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
            track_id        INTEGER REFERENCES tracks(id) ON DELETE CASCADE,
            position        INTEGER NOT NULL,
            PRIMARY KEY (playlist_id, track_id)
        );

        CREATE TABLE IF NOT EXISTS cue_points (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            track_id        INTEGER REFERENCES tracks(id) ON DELETE CASCADE,
            position_ms     INTEGER NOT NULL,
            label           TEXT,
            color           TEXT DEFAULT '#FF0000',
            cue_type        TEXT DEFAULT 'hot_cue' CHECK(cue_type IN ('hot_cue', 'loop_in', 'loop_out', 'fade_in', 'fade_out')),
            number          INTEGER CHECK(number BETWEEN 0 AND 7),
            created_at      TEXT NOT NULL
        );
    """)
    conn.commit()

    # Migrate existing DBs that predate the MusicBrainz columns
    existing = {row[1] for row in conn.execute("PRAGMA table_info(tracks)")}
    for col, typedef in [
        ("mb_recording_id", "TEXT"),
        ("genre",           "TEXT"),
        ("producers",       "TEXT"),
        ("remixers",        "TEXT"),
        ("sampled_tracks",  "TEXT"),
        ("mb_enriched_at",  "TEXT"),
        ("local_path",      "TEXT"),
        ("camelot",         "TEXT"),
    ]:
        if col not in existing:
            conn.execute(f"ALTER TABLE tracks ADD COLUMN {col} {typedef}")
    conn.commit()
    conn.close()


def upsert_track(tidal_id, title, artist, album=None, isrc=None,
                 duration_ms=None, tidal_url=None, cover_url=None):
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    conn.execute("""
        INSERT INTO tracks (tidal_id, title, artist, album, isrc, duration_ms,
                            tidal_url, cover_url, synced_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(tidal_id) DO UPDATE SET
            title=excluded.title, artist=excluded.artist, album=excluded.album,
            isrc=excluded.isrc, duration_ms=excluded.duration_ms,
            tidal_url=excluded.tidal_url, cover_url=excluded.cover_url,
            synced_at=excluded.synced_at, updated_at=excluded.updated_at
    """, (tidal_id, title, artist, album, isrc, duration_ms, tidal_url, cover_url, now, now))
    conn.commit()
    conn.close()


def upsert_playlist(tidal_id, name, description=None, track_count=None):
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    conn.execute("""
        INSERT INTO playlists (tidal_id, name, description, track_count, synced_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(tidal_id) DO UPDATE SET
            name=excluded.name, description=excluded.description,
            track_count=excluded.track_count, synced_at=excluded.synced_at
    """, (tidal_id, name, description, track_count, now))
    conn.commit()
    conn.close()


def link_track_to_playlist(playlist_tidal_id, track_tidal_id, position):
    conn = get_connection()
    playlist = conn.execute("SELECT id FROM playlists WHERE tidal_id=?", (playlist_tidal_id,)).fetchone()
    track = conn.execute("SELECT id FROM tracks WHERE tidal_id=?", (track_tidal_id,)).fetchone()
    if playlist and track:
        conn.execute("""
            INSERT OR REPLACE INTO playlist_tracks (playlist_id, track_id, position)
            VALUES (?, ?, ?)
        """, (playlist["id"], track["id"], position))
        conn.commit()
    conn.close()


def update_analysis(tidal_id, bpm=None, musical_key=None, camelot=None, energy=None, loudness_lufs=None):
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    conn.execute("""
        UPDATE tracks SET bpm=?, musical_key=?, camelot=?, energy=?, loudness_lufs=?,
                          analyzed_at=?, updated_at=?
        WHERE tidal_id=?
    """, (bpm, musical_key, camelot, energy, loudness_lufs, now, now, tidal_id))
    conn.commit()
    conn.close()


def add_cue_point(track_tidal_id, position_ms, label=None, color="#FF0000",
                  cue_type="hot_cue", number=None):
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    track = conn.execute("SELECT id FROM tracks WHERE tidal_id=?", (track_tidal_id,)).fetchone()
    if not track:
        conn.close()
        raise ValueError(f"Track {track_tidal_id} not found in library")
    conn.execute("""
        INSERT INTO cue_points (track_id, position_ms, label, color, cue_type, number, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (track["id"], position_ms, label, color, cue_type, number, now))
    conn.commit()
    conn.close()


def update_mb_enrichment(tidal_id, mb_recording_id=None, genre=None,
                         producers=None, remixers=None, sampled_tracks=None):
    import json
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    conn.execute("""
        UPDATE tracks SET mb_recording_id=?, genre=?, producers=?, remixers=?,
                          sampled_tracks=?, mb_enriched_at=?, updated_at=?
        WHERE tidal_id=?
    """, (
        mb_recording_id, genre,
        json.dumps(producers or []),
        json.dumps(remixers or []),
        json.dumps(sampled_tracks or []),
        now, now, tidal_id,
    ))
    conn.commit()
    conn.close()


def set_local_path(tidal_id: str, path: str):
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    conn.execute("UPDATE tracks SET local_path=?, updated_at=? WHERE tidal_id=?", (path, now, tidal_id))
    conn.commit()
    conn.close()


def get_first_playlist_name(tidal_id: str) -> str | None:
    conn = get_connection()
    row = conn.execute("""
        SELECT pl.name FROM playlists pl
        JOIN playlist_tracks pt ON pt.playlist_id = pl.id
        JOIN tracks t ON t.id = pt.track_id
        WHERE t.tidal_id = ?
        ORDER BY pt.position
        LIMIT 1
    """, (tidal_id,)).fetchone()
    conn.close()
    return row[0] if row else None


def get_tracks_needing_enrichment():
    conn = get_connection()
    rows = conn.execute(
        "SELECT tidal_id, title, artist, isrc FROM tracks WHERE mb_enriched_at IS NULL AND isrc IS NOT NULL"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_tracks_needing_analysis():
    conn = get_connection()
    rows = conn.execute(
        "SELECT tidal_id, title, artist, local_path FROM tracks WHERE analyzed_at IS NULL"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def clear_cue_points(tidal_id: str):
    conn = get_connection()
    track = conn.execute("SELECT id FROM tracks WHERE tidal_id=?", (tidal_id,)).fetchone()
    if track:
        conn.execute("DELETE FROM cue_points WHERE track_id=?", (track["id"],))
        conn.commit()
    conn.close()


def get_track_with_cues(tidal_id):
    conn = get_connection()
    track = conn.execute("SELECT * FROM tracks WHERE tidal_id=?", (tidal_id,)).fetchone()
    if not track:
        conn.close()
        return None
    cues = conn.execute(
        "SELECT * FROM cue_points WHERE track_id=? ORDER BY position_ms", (track["id"],)
    ).fetchall()
    conn.close()
    return {"track": dict(track), "cue_points": [dict(c) for c in cues]}


def get_library_stats():
    conn = get_connection()
    stats = {
        "total_tracks": conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0],
        "analyzed_tracks": conn.execute("SELECT COUNT(*) FROM tracks WHERE analyzed_at IS NOT NULL").fetchone()[0],
        "total_playlists": conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0],
        "total_cue_points": conn.execute("SELECT COUNT(*) FROM cue_points").fetchone()[0],
    }
    conn.close()
    return stats
