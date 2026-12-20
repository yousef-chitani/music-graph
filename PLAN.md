# Project Plan — Music Graph Explorer

**Goal:** A local-first, zero-API-key-by-default web app that turns a song, album, artist, or playlist (YouTube Music, Bandcamp, or SoundCloud) into an interactive discovery graph — and optimizes/blends playlists across a multidimensional genre/sound vector space.

---

## Status Overview

### v1 — Core Interactive Explorer (DONE)
- Seed from YouTube Music / Bandcamp / SoundCloud URLs (via `yt-dlp`) or plain-text `"Artist"` / `"Artist - Track"` queries.
- Default `discover` mode fans out directly to collaborators, producers, remixers, labelmates, and ListenBrainz scene peers (plus full track credits, releases/labels, and samples).
- Cytoscape.js graph with **Radial Branches** (non-overlapping wedge tree), **Force (COSE)**, **Tree**, **Concentric**, **Radial by Type**, and **Unoverlap**.
- Artist profile pics & cover art (Cover Art Archive + Deezer public search).
- **10s Taste Tour** — native HTML5 audio playing 10s from the middle of each unheard artist's top track preview (Deezer).
- **Link 2 Artists** — bidirectional 1–3 hop shortest-path finder highlighting bridge artists and edges.
- **New For You** audition list + **Already Know** (`localStorage`, cascades from Album/EP → tracks) + **Saved Trail** copy.
- Local SQLite HTTP cache (`cache.db`) with MusicBrainz 1 req/sec rate limiting.

### v2 — Playlist Seeding, Vector Blend/Optimiser & Deeper Underground Coverage (NEXT)
1. **Playlist seeds:** Paste a YT Music playlist, Bandcamp collection/album, or SoundCloud set → resolve all tracks and highlight **bridge artists/producers** connecting multiple tracks.
2. **Genre Vector Space: Playlist Blend, Stitching & Optimised Ordering:**
   - Embed each track/artist as a vector in a multidimensional genre/sound space (weighted TF-IDF micro-genre tags from MusicBrainz / Last.fm / Bandcamp + ListenBrainz co-listening similarity).
   - **Two-playlist blend / stitching:** Compute a smooth track-by-track trajectory from Playlist A to Playlist B (or Start Track → End Track), minimizing consecutive jump distance.
   - **Arbitrary direction steering:** Apply a steering/waypoint vector (e.g. `+club, +glitch, −rap`, or bend toward `shoegaze`) so the path curves closer to target genres instead of taking a straight line.
   - **Single-playlist optimiser:** Reorder an existing playlist to minimize total jump distance (shortest-path / TSP ordering), with optional locked start/end tracks or directional arc.
   - **Bridge gap suggestions:** Flag the largest jump in a playlist and suggest 1–2 outside bridge tracks from the graph to smooth the transition.
3. **Hub-dampening filter:** Toggle/slider to hide or down-rank ultra-mainstream hub artists so ListenBrainz peers stay deeper in the scene.
4. **SoundCloud reposts branch:** Pull an artist's recent SoundCloud reposts via `yt-dlp` as a live taste/scene edge.
5. **Discogs + Last.fm connectors (optional free keys):** Fill in missing electronic/club remix credits and richer micro-genre similarity.
6. **Bandcamp page metadata parser:** Grab underground releases, tags, and credits not yet indexed in MusicBrainz.

### v3 — Live Scene & Personalization
1. **Shared tour / festival bills:** Pull co-billed artists from MusicBrainz Events (+ optional Setlist.fm API).
2. **SQLite taste memory:** Move **Already Know / Heard**, **Liked**, and **Hidden** from browser `localStorage` into SQLite.
3. **Export:** Export any discovered branch, optimised playlist, or saved trail to a YouTube Music playlist, M3U, or Markdown notes.

---

## Vector Blend / Optimiser Design Sketch

```mermaid
flowchart TD
    IN["Input: Playlist A (+ optional Playlist B)\nor Start Track → End Track"] --> VEC["1. Embed each track/artist as a vector\n(weighted genre/micro-genre tags + ListenBrainz overlap)"]
    VEC --> DIR["2. Apply optional steering vector\n(e.g. w1·club + w2·shoegaze − w3·pop)"]
    DIR --> OPT["3. Solve optimal ordering / stitching\n(minimum jump distance along the curved path)"]
    OPT --> GAP["4. Flag biggest transitions &\nsuggest bridge tracks from graph"]
    GAP --> OUT["Output: Smooth ordered/blended playlist\nwith per-transition explanation"]
```
