# Tidal DJ Library Manager

A CLI tool that syncs your Tidal playlists into a local DJ library with audio analysis, MusicBrainz metadata enrichment, organized file storage, and Rekordbox export.

## Features

### Tidal Sync
- Pulls all playlists and tracks from your Tidal account via OAuth
- Stores full track metadata: title, artist, album, ISRC, duration, cover art
- Saves session token so re-authentication is not required on every run

### Audio Analysis
- Downloads each track as 128kbps MP3 via yt-dlp + ffmpeg
- Files saved to `playlists/<playlist name>/<artist> - <title>.mp3`
- BPM detection using harmonic/percussive source separation for cleaner rhythm isolation
- Half/double BPM correction to keep results in the 90–180 range
- Musical key detection using Krumhansl-Schmuckler profiles on the harmonic signal
- Camelot wheel notation (e.g. `8A`, `6B`) for harmonic mixing
- Energy and loudness (dBFS) analysis
- Up to 5 structural cue points detected per track using MFCC novelty curve
- 4 parallel workers for faster processing

### MusicBrainz Enrichment
- Looks up each track by ISRC against the MusicBrainz database
- Extracts genre, producers, remixers, and sampled tracks
- Rate-limited to respect MusicBrainz API guidelines
- Tracks not found are marked so they are not retried on every run

### Local Database
SQLite database (`library.db`) stores per track:

| Field | Source |
|---|---|
| title, artist, album, ISRC, duration | Tidal |
| bpm, musical_key, camelot, energy, loudness_lufs | librosa analysis |
| genre, producers, remixers, sampled_tracks | MusicBrainz |
| cue_points (up to 5) | librosa structural detection |
| local_path | local filesystem |
| description, rating, tags | personal metadata |

### Rekordbox Export
- Exports library to Rekordbox XML format via pyrekordbox
- Includes cue points, BPM, and key data

## Stack

```
tidalapi        — Tidal OAuth + playlist/track API
yt-dlp + ffmpeg — audio download and conversion
librosa         — BPM, key, energy, cue point analysis
musicbrainzngs  — genre, producer, remixer, samples metadata
SQLite          — local library database
pyrekordbox     — Rekordbox XML export
rich            — CLI progress and output
```

## Setup

```bash
pip install -r requirements.txt
```

On first run, `python main.py sync` will open a Tidal OAuth URL in your browser to authenticate. The session is saved locally for future runs.

## Commands

```bash
python main.py sync       # pull all Tidal playlists and tracks into local DB
python main.py analyze    # download audio and run BPM/key/cue analysis
python main.py enrich     # fetch genre, producer, remixer data from MusicBrainz
python main.py show <id>  # show track metadata and cue points
python main.py cue <id> <MM:SS> --label "Drop" --color red
python main.py describe <id> "dark afrobeat opener"
python main.py rate <id> 5
python main.py export     # export to Rekordbox XML
python main.py status     # show library stats
```

## Requirements

- Python 3.10–3.13 (not 3.14 — some dependencies not yet compatible)
- ffmpeg installed and on PATH

## License

Licensed under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).

**Educational use only.** This project is intended for personal DJ library organisation and music analysis research. Any audio files downloaded using this tool are for private, non-commercial use only. This project does not condone piracy or redistribution of copyrighted material. Users are responsible for complying with Tidal's Terms of Service and applicable copyright law in their jurisdiction.
