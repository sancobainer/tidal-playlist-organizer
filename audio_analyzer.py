import os
import numpy as np
import librosa
from scipy.signal import find_peaks
import library_db
from rich.console import Console
from rich.progress import track as progress_track

console = Console()

AUDIO_CACHE_DIR = os.getenv("AUDIO_CACHE_DIR", "./audio_cache")
PLAYLISTS_DIR   = os.getenv("PLAYLISTS_DIR", "./playlists")

# Minimum gap between detected section boundaries (seconds)
_MIN_SECTION_GAP_S = 10.0
_MAX_CUE_POINTS = 5


def _download_audio(stream_url: str, output_path: str) -> bool:
    """Download audio from a direct stream URL as 128kbps mp3. Returns True on success."""
    import yt_dlp
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_path.replace(".mp3", ".%(ext)s"),
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "128",
        }],
        "quiet": True,
        "no_warnings": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([stream_url])
        return True
    except Exception:
        return False


# Camelot wheel mapping: (note_index, is_minor) -> Camelot code
# note_index 0=C, 1=C#, 2=D, ... 11=B
_CAMELOT = {
    (0,  False): "8B",  (0,  True): "5A",
    (1,  False): "3B",  (1,  True): "12A",
    (2,  False): "10B", (2,  True): "7A",
    (3,  False): "5B",  (3,  True): "2A",
    (4,  False): "12B", (4,  True): "9A",
    (5,  False): "7B",  (5,  True): "4A",
    (6,  False): "2B",  (6,  True): "11A",
    (7,  False): "9B",  (7,  True): "6A",
    (8,  False): "4B",  (8,  True): "1A",
    (9,  False): "11B", (9,  True): "8A",
    (10, False): "6B",  (10, True): "3A",
    (11, False): "1B",  (11, True): "10A",
}
_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def _detect_key(y_harmonic: np.ndarray, sr: int) -> tuple[str, str]:
    """
    Estimate musical key from the harmonic signal using Krumhansl-Schmuckler profiles.
    Returns (key_string, camelot_code).
    """
    chroma = librosa.feature.chroma_cqt(y=y_harmonic, sr=sr)
    chroma_mean = chroma.mean(axis=1)

    major = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    minor = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

    best_r, best_note, best_minor = -np.inf, 0, False
    for i in range(12):
        r_maj = np.corrcoef(chroma_mean, np.roll(major, i))[0, 1]
        r_min = np.corrcoef(chroma_mean, np.roll(minor, i))[0, 1]
        if r_maj > best_r:
            best_r, best_note, best_minor = r_maj, i, False
        if r_min > best_r:
            best_r, best_note, best_minor = r_min, i, True

    scale = "minor" if best_minor else "major"
    key_str = f"{_NOTE_NAMES[best_note]} {scale}"
    camelot = _CAMELOT[(best_note, best_minor)]
    return key_str, camelot


def _detect_sections(y: np.ndarray, sr: int) -> list[dict]:
    """
    Detect structural section boundaries using MFCC novelty curve.
    Fast O(n) approach — no recurrence matrix.
    """
    hop = 512
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13, hop_length=hop)

    # Novelty = L2 norm of frame-to-frame MFCC difference
    diff = np.diff(mfcc, axis=1)
    novelty = np.linalg.norm(diff, axis=0)
    # Smooth with a half-second window
    win = max(1, int(sr / hop / 2))
    novelty = np.convolve(novelty, np.ones(win) / win, mode="same")

    wait_frames = int(_MIN_SECTION_GAP_S * sr / hop)
    peaks, _ = find_peaks(
        novelty,
        height=np.mean(novelty) + np.std(novelty) * 0.5,
        distance=wait_frames,
    )

    frame_times = librosa.frames_to_time(peaks, sr=sr, hop_length=hop)
    duration = librosa.get_duration(y=y, sr=sr)

    # Filter boundaries too close to start/end, then keep the strongest peaks only
    candidates = [t for t in frame_times if _MIN_SECTION_GAP_S < t < duration - _MIN_SECTION_GAP_S]
    # Pick evenly spaced across the track if more candidates than allowed
    if len(candidates) > _MAX_CUE_POINTS - 1:
        indices = np.linspace(0, len(candidates) - 1, _MAX_CUE_POINTS - 1, dtype=int)
        candidates = [candidates[i] for i in indices]

    cues = [{"position_ms": 0, "label": "Start"}]
    for i, t in enumerate(candidates, start=1):
        cues.append({"position_ms": int(t * 1000), "label": f"Section {i}"})

    return cues


def _correct_bpm(bpm: float) -> float:
    """Fold BPM into the 90-180 range to fix half/double tempo errors."""
    while bpm < 90:
        bpm *= 2
    while bpm > 180:
        bpm /= 2
    return bpm


def _analyze_audio(file_path: str) -> tuple[dict, list[dict]]:
    """Analyze audio with librosa. Returns (analysis_dict, cue_points_list)."""
    y, sr = librosa.load(file_path, sr=22050, mono=True)

    # Separate harmonic (pitched) and percussive (drums) components
    y_harmonic, y_percussive = librosa.effects.hpss(y)

    # BPM — beat track on percussive signal for cleaner rhythm detection
    onset_env = librosa.onset.onset_strength(y=y_percussive, sr=sr, aggregate=np.median)
    tempo_candidates = librosa.beat.tempo(onset_envelope=onset_env, sr=sr, ac_size=8.0)
    bpm = _correct_bpm(float(np.atleast_1d(tempo_candidates)[0]))

    # Confirm with beat_track using the corrected BPM as prior
    tempo2, _ = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, bpm=bpm)
    tempo2 = _correct_bpm(float(np.atleast_1d(tempo2)[0]))
    if abs(tempo2 - bpm) <= 3.0:
        bpm = tempo2

    # Key — run on harmonic signal only (removes drum noise)
    musical_key, camelot = _detect_key(y_harmonic, sr)

    # Energy (RMS mean, normalized 0-1 relative to full-scale)
    rms = librosa.feature.rms(y=y)[0]
    energy = float(np.mean(rms))

    # Loudness approximation via integrated RMS in dBFS
    rms_db = librosa.amplitude_to_db(np.array([np.sqrt(np.mean(y ** 2))]))
    loudness_lufs = round(float(rms_db[0]), 2)

    # Structural cue points
    cue_points = _detect_sections(y, sr)

    analysis = {
        "bpm": round(bpm, 2),
        "musical_key": musical_key,
        "camelot": camelot,
        "energy": round(energy, 6),
        "loudness_lufs": loudness_lufs,
    }
    return analysis, cue_points


_WORKERS = 4


def _safe_filename(name: str) -> str:
    """Strip characters not allowed in folder/file names."""
    return "".join(c for c in name if c not in r'\/:*?"<>|').strip()


def _resolve_output_path(tidal_id: str, artist: str, title: str) -> str:
    """
    Return the permanent path for a track file.
    Uses the track's first playlist as the folder, or 'Unsorted' if none.
    Skips download if the file already exists (deduplication).
    """
    playlist_name = library_db.get_first_playlist_name(tidal_id) or "Unsorted"
    folder = os.path.join(PLAYLISTS_DIR, _safe_filename(playlist_name))
    os.makedirs(folder, exist_ok=True)
    filename = _safe_filename(f"{artist} - {title}.mp3")
    return os.path.join(folder, filename)


def _process_track(track: dict, session) -> str:
    """Download and analyse a single track. Returns a status string."""
    tidal_id = track["tidal_id"]
    artist   = track["artist"]
    title    = track["title"]

    # Prefer the stored path so we don't re-download a file that moved playlists
    stored_path = track.get("local_path")
    if stored_path and os.path.exists(stored_path):
        out_path = stored_path
    else:
        out_path = _resolve_output_path(tidal_id, artist, title)
        if not os.path.exists(out_path):
            try:
                stream_url = session.track(int(tidal_id)).get_url()
                if not _download_audio(stream_url, out_path):
                    return f"[red]✗ download failed:[/red] {artist} - {title}"
            except Exception as e:
                return f"[red]✗ {artist} - {title}: {e}[/red]"

    try:
        library_db.set_local_path(tidal_id, out_path)
        analysis, cue_points = _analyze_audio(out_path)
        library_db.update_analysis(tidal_id, **analysis)

        library_db.clear_cue_points(tidal_id)
        for i, cue in enumerate(cue_points):
            library_db.add_cue_point(
                tidal_id,
                position_ms=cue["position_ms"],
                label=cue["label"],
                cue_type="hot_cue",
                number=i if i < 8 else None,
            )
        return f"[green]✓[/green] {artist} - {title} | bpm={analysis['bpm']} key={analysis['musical_key']}"

    except Exception as e:
        return f"[red]✗ {artist} - {title}: {e}[/red]"


def analyze_library():
    from tidal_sync import get_session
    from concurrent.futures import ThreadPoolExecutor, as_completed

    os.makedirs(AUDIO_CACHE_DIR, exist_ok=True)
    os.makedirs(PLAYLISTS_DIR, exist_ok=True)
    pending = library_db.get_tracks_needing_analysis()

    if not pending:
        console.print("[green]All tracks already analyzed.[/green]")
        return

    session = get_session()
    console.print(f"[bold]Analyzing {len(pending)} tracks with {_WORKERS} workers...[/bold]\n")

    done = failed = 0
    with ThreadPoolExecutor(max_workers=_WORKERS) as executor:
        futures = {executor.submit(_process_track, t, session): t for t in pending}
        for future in as_completed(futures):
            msg = future.result()
            console.print(f"  {msg}  [{done + failed + 1}/{len(pending)}]")
            if "✗" in msg:
                failed += 1
            else:
                done += 1

    console.print(f"\n[green]Done.[/green] {done} analyzed, {failed} failed.")
