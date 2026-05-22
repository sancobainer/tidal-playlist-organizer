import os
import xml.etree.ElementTree as ET
from datetime import datetime
from library_db import get_connection

OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./output")


def _ms_to_seconds(ms):
    return ms / 1000.0


def export_rekordbox():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    conn = get_connection()

    tracks = conn.execute("SELECT * FROM tracks").fetchall()
    playlists = conn.execute("SELECT * FROM playlists").fetchall()

    root = ET.Element("DJ_PLAYLISTS", Version="1.0.0")
    product = ET.SubElement(root, "PRODUCT",
                            Name="TidalDJLibrary", Version="1.0", Company="Custom")

    collection = ET.SubElement(root, "COLLECTION", Entries=str(len(tracks)))

    track_id_map = {}  # tidal_id -> rekordbox TrackID (1-based index)

    for idx, track in enumerate(tracks, start=1):
        track_id_map[track["tidal_id"]] = idx
        t = dict(track)

        attribs = {
            "TrackID": str(idx),
            "Name": t["title"],
            "Artist": t["artist"],
            "Album": t["album"] or "",
            "Kind": "TIDAL",
            "TotalTime": str(int((t["duration_ms"] or 0) / 1000)),
            "DateAdded": t["synced_at"][:10] if t["synced_at"] else "",
        }
        if t["bpm"]:
            attribs["AverageBpm"] = str(t["bpm"])
        if t["musical_key"]:
            attribs["Tonality"] = t["musical_key"]
        if t["rating"]:
            attribs["Rating"] = str(t["rating"] * 51)  # Rekordbox uses 0-255
        if t["tidal_url"]:
            attribs["Location"] = t["tidal_url"]
        if t["description"]:
            attribs["Comments"] = t["description"]

        track_el = ET.SubElement(collection, "TRACK", **attribs)

        # Cue points
        cues = conn.execute(
            "SELECT * FROM cue_points WHERE track_id=? ORDER BY position_ms",
            (t["id"],)
        ).fetchall()

        for cue in cues:
            c = dict(cue)
            cue_attribs = {
                "Type": "0" if c["cue_type"] == "hot_cue" else "1",
                "Start": str(_ms_to_seconds(c["position_ms"])),
                "Num": str(c["number"]) if c["number"] is not None else "-1",
            }
            if c["label"]:
                cue_attribs["Name"] = c["label"]
            if c["color"]:
                cue_attribs["Red"] = str(int(c["color"][1:3], 16))
                cue_attribs["Green"] = str(int(c["color"][3:5], 16))
                cue_attribs["Blue"] = str(int(c["color"][5:7], 16))
            ET.SubElement(track_el, "POSITION_MARK", **cue_attribs)

    # Playlists
    playlists_el = ET.SubElement(root, "PLAYLISTS")
    root_node = ET.SubElement(playlists_el, "NODE", Type="0", Name="ROOT", Count=str(len(playlists)))

    for pl in playlists:
        pl = dict(pl)
        playlist_tracks = conn.execute("""
            SELECT t.tidal_id FROM playlist_tracks pt
            JOIN tracks t ON t.id = pt.track_id
            WHERE pt.playlist_id = ?
            ORDER BY pt.position
        """, (pl["id"],)).fetchall()

        node = ET.SubElement(root_node, "NODE",
                             Name=pl["name"], Type="1",
                             KeyType="0", Entries=str(len(playlist_tracks)))
        for pt in playlist_tracks:
            tid = track_id_map.get(pt["tidal_id"])
            if tid:
                ET.SubElement(node, "TRACK", Key=str(tid))

    conn.close()

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(OUTPUT_DIR, f"rekordbox_{timestamp}.xml")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)
    print(f"Exported to {out_path}")
    return out_path
