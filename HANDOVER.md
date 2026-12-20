# Handover — Music Graph Explorer

**Repo:** https://github.com/yousef-chitani/music-graph (branch `main`, MIT license)  
**Local path:** `C:\Users\FQN\.gemini\antigravity\scratch\music-graph`  
**Stack:** Python 3.10+ (FastAPI + Uvicorn + `yt-dlp` + stdlib `urllib`/`sqlite3`) + single-file Cytoscape.js frontend (`static/index.html`). No Node build step, no API keys required for v1.

---

## Run Locally

```bash
pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:8787**.

---

## File Map

| File | Role |
|---|---|
| `app.py` | FastAPI server & REST endpoints, serves `static/index.html` on port `8787` |
| `providers.py` | MusicBrainz, ListenBrainz, Cover Art Archive, Deezer, and `yt-dlp` connectors; graph expansion & `find_artist_path()` |
| `cache.py` | SQLite HTTP cache (`cache.db`, gitignored) + thread-safe 1 req/sec MusicBrainz rate limiter |
| `static/index.html` | Entire frontend: Cytoscape.js graph, layouts, artwork loader, inspector, New For You list, Link 2 Artists bar, 10s Taste Tour |
| `PLAN.md` | Full phased roadmap (v1 done, v2/v3 next) including Genre Vector Space playlist blending/optimising |

## API Endpoints (`app.py`)

- `GET /api/seed?q=...` — resolve text query or YT Music / Bandcamp / SoundCloud URL into MusicBrainz seed candidates
- `GET /api/expand/{node_type}/{mbid}?mode=discover` — expand `artist` (`discover`, `credits`, `releases`, `peers`), `recording`, `release`, or `label`
- `GET /api/preview?q=...&url=...` — resolve YouTube / SoundCloud embed URL via `yt-dlp`
- `GET /api/link?a=...&b=...&max_hops=3` — bidirectional shortest-path linker between two artists (1–3 hops)
- `GET /api/taste?name=...` — Deezer artist top track + 30s MP3 preview URL (15-min cache since tokens expire)
- `GET /api/art?type=...&mbid=...&name=...&artist=...` — Cover Art Archive (releases) with Deezer fallback
- `GET /api/cache/stats` — SQLite cache entry count and size

---

## Current State & Known Gaps

- **Working & committed:** v1 core explorer, Radial Branches wedge layout, Unoverlap, artwork, album→tracks `Already Know` cascading, duplicate-MBID self-link guard, Link 2 Artists, 10s Taste Tour, MIT license.
- **Last commit before this handover:** `bbcc2f7` (`Add MIT license`).
- **Known limits / unverified items:**
  - `Already Know` and `Saved Trail` currently live in browser `localStorage` (not SQLite).
  - Live Bandcamp and SoundCloud URL seeding via `yt-dlp` has not been exhaustively tested across edge-case URLs.
  - Some YouTube videos block iframe embedding (fallback link *Open on youtube ↗* is provided).
  - Deezer `/api/taste` relies on unauthenticated public search, so preview tokens expire after ~15 minutes and occasional artist name collisions are possible.
  - ListenBrainz `similar-recordings` is sparse on very recent releases (handled by auto-branching 1 hop via the primary artist in `discover` mode).
  - The local background server is not currently running (stopped on system restart).

---

## Recommended Next Steps (Start Here)

1. **Playlist ingestion (`yt-dlp`):** Add `GET /api/playlist?url=...` to extract all tracks from a YT Music playlist, Bandcamp album, or SoundCloud set and map them to MusicBrainz IDs + tags.
2. **Genre Vector Space engine (new `vectors.py`):**
   - Build weighted tag vectors (TF-IDF over MusicBrainz tags, optionally Bandcamp/Last.fm later) + ListenBrainz similarity blending.
   - Implement cosine/weighted distance, optional steering vector (`+genre_a - genre_b`), single-playlist ordering (nearest-neighbor + 2-opt TSP), two-playlist stitching, and bridge-gap detection.
   - Expose `POST /api/playlist/optimize` and `POST /api/playlist/blend`, returning the ordered tracks plus per-transition explanation and suggested bridge tracks.
3. **Frontend panel:** Add a **Blend / Optimize** drawer/mode to paste 1 or 2 playlists, tune steering weights, inspect jump scores, and preview transitions.
4. **Quick wins alongside v2:** Add the hub-dampening slider and move `Already Know` / `Saved Trail` to SQLite.
