# Music Graph Explorer

A local, interactive music discovery graph. Seed it with an artist, track, album, or a YouTube Music / Bandcamp / SoundCloud URL, then branch outward through **hard credits** (collaborators, producers, remixers, labels, samples) and **scene peers** — with inline previews, cover art, and a "Link 2 Artists" shortest-path finder.

- **Zero API keys required** — pulls live from [MusicBrainz](https://musicbrainz.org/), [ListenBrainz](https://listenbrainz.org/), [Cover Art Archive](https://coverartarchive.org/), Deezer public search, and `yt-dlp`.
- **Tiny local footprint** — fetches on demand and caches results in a local `cache.db` SQLite file (a few MB).

## Quick Start

Requires **Python 3.10+**.

```bash
pip install -r requirements.txt
python app.py
```

Then open **http://127.0.0.1:8787** in your browser.

## Tips

- **Seed:** Paste a YouTube Music, Bandcamp, or SoundCloud link, or type an artist/track (e.g. `Ninajirachi` or `underscores - Music`).
- **Branch:** Double-click any node (or use the inspector buttons) to expand it into new artists, releases, labels, or full track credits.
- **Audition new music:** Use the **New For You** sidebar to 1-click preview (`▶`) or mark artists/albums you already know (`✓` — marking an album automatically marks all its tracks).
- **Link 2 Artists:** Click **Link 2 Artists** in the top bar to find 1–3 hop paths connecting any two artists.
- **Layout controls:** Switch between **Radial Branches**, **Force (COSE)**, **Tree**, and **Concentric**, or click **Radial by Type** / **Unoverlap** anytime.

## Roadmap & Handover

- [PLAN.md](PLAN.md) — v1 status, v2 (Playlist Seeding + Genre Vector Space blending/optimising), and v3 roadmap.
- [HANDOVER.md](HANDOVER.md) — architecture, file map, API endpoints, known gaps, and next steps for picking up development.
