import os
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from cache import cache_stats
from providers import (
    expand_artist,
    expand_label,
    expand_recording,
    expand_release,
    find_artist_path,
    resolve_artist_taste,
    resolve_artwork,
    resolve_preview,
    search_seed,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

app = FastAPI(title="Music Graph Explorer (v1)")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/seed")
def api_seed(q: str = Query(..., min_length=1)):
    try:
        return search_seed(q)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/expand/{node_type}/{mbid}")
def api_expand(node_type: str, mbid: str, mode: str = "discover"):
    try:
        if node_type == "artist":
            return expand_artist(mbid, mode=mode)
        if node_type == "recording":
            return expand_recording(mbid)
        if node_type == "release":
            return expand_release(mbid)
        if node_type == "label":
            return expand_label(mbid)
        raise HTTPException(status_code=400, detail=f"Unsupported node_type: {node_type}")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/preview")
def api_preview(q: str = Query(""), url: Optional[str] = None):
    try:
        return resolve_preview(q, url=url)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/link")
def api_link(
    a: str = Query(..., min_length=1),
    b: str = Query(..., min_length=1),
    max_hops: int = Query(3, ge=1, le=3),
):
    try:
        return find_artist_path(a, b, max_hops=max_hops)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/taste")
def api_taste(name: str = Query(..., min_length=1)):
    return resolve_artist_taste(name)


@app.get("/api/art")
def api_art(
    type: str = Query(...),
    mbid: str = Query(""),
    name: str = Query(""),
    artist: str = Query(""),
):
    return {"image": resolve_artwork(type, mbid, name, artist)}


@app.get("/api/cache/stats")
def api_cache_stats():
    return cache_stats()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8787, reload=False)
