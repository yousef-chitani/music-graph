import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import yt_dlp

from cache import cache_get, cache_set, fetch_json

MB_BASE = "https://musicbrainz.org/ws/2"
LB_SIMILAR_BASE = "https://labs.api.listenbrainz.org/similar-artists/json"
LB_SIMILAR_REC_BASE = "https://labs.api.listenbrainz.org/similar-recordings/json"
LB_ALGO = "session_based_days_9000_session_300_contribution_5_threshold_15_limit_50_skip_30"
GENERIC_TAGS = {"electronic", "pop", "rock", "indie", "hip hop", "rap", "dance", "alternative", "experimental", "music"}
SKIP_ARTIST_RELS = {
    "named after artist",
    "tribute",
    "parent",
    "sibling",
    "married",
    "involved with",
    "supporting musician",
}

URL_RE = re.compile(r"^https?://", re.IGNORECASE)
NOISE_RE = re.compile(
    r"\s*[\(\[]\s*(official\s*(music\s*)?(video|audio|visualizer|lyric\s*video)|lyric\s*video|audio|visualizer|hd|4k|hq|explicit|clean|[^\w\s]+)\s*[\)\]]",
    re.IGNORECASE,
)
FEAT_RE = re.compile(r"\s*[\(\[]\s*(feat\.?|ft\.?|featuring)\s+[^\)\]]+[\)\]]", re.IGNORECASE)


def _mb_url(path: str, params: Dict[str, Any]) -> str:
    q = dict(params)
    q["fmt"] = "json"
    return f"{MB_BASE}/{path}?{urllib.parse.urlencode(q)}"


def _clean_title(text: str) -> str:
    s = NOISE_RE.sub("", text or "")
    s = FEAT_RE.sub("", s)
    # Strip trailing standalone emoji / symbol decorations
    s = re.sub(r"[\s\U00010000-\U0010ffff\u2600-\u27bf]+$", "", s)
    return s.strip()


def _split_artist_title(raw: str) -> Tuple[Optional[str], str]:
    cleaned = _clean_title(raw)
    for sep in (" - ", " – ", " — ", " | "):
        if sep in cleaned:
            left, right = cleaned.split(sep, 1)
            if left.strip() and right.strip():
                return left.strip(), right.strip()
    return None, cleaned


def _extract_links_from_rels(rels: List[Dict[str, Any]]) -> Dict[str, str]:
    links: Dict[str, str] = {}
    for rel in rels or []:
        url_obj = rel.get("url")
        if not url_obj:
            continue
        res = url_obj.get("resource", "")
        low = res.lower()
        if "bandcamp.com" in low and "bandcamp" not in links:
            links["bandcamp"] = res
        elif "soundcloud.com" in low and "soundcloud" not in links:
            links["soundcloud"] = res
        elif ("youtube.com" in low or "youtu.be" in low) and "youtube" not in links:
            links["youtube"] = res
        elif "discogs.com" in low and "discogs" not in links:
            links["discogs"] = res
    return links


def _extract_tags(obj: Dict[str, Any], limit: int = 6) -> List[str]:
    tags = obj.get("tags") or []
    sorted_tags = sorted(tags, key=lambda t: t.get("count", 0), reverse=True)
    return [t["name"] for t in sorted_tags[:limit] if t.get("name")]


def _make_node(
    node_id: str,
    node_type: str,
    mbid: str,
    label: str,
    *,
    subtitle: str = "",
    tags: Optional[List[str]] = None,
    links: Optional[Dict[str, str]] = None,
    score: Optional[float] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "mbid": mbid,
        "label": label,
        "subtitle": subtitle,
        "tags": tags or [],
        "links": links or {},
        "score": score,
        "meta": meta or {},
    }


def _make_edge(
    source: str,
    target: str,
    relation: str,
    layer: str,
    detail: str = "",
    weight: float = 1.0,
) -> Dict[str, Any]:
    edge_id = f"{source}__{relation}__{target}"
    return {
        "id": edge_id,
        "source": source,
        "target": target,
        "relation": relation,
        "layer": layer,  # "hard" | "label" | "sample" | "soft"
        "detail": detail or relation.replace("_", " "),
        "weight": weight,
    }


def _dedupe_graph(
    nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]
) -> Dict[str, Any]:
    node_map: Dict[str, Dict[str, Any]] = {}
    for n in nodes:
        nid = n["id"]
        if nid not in node_map:
            node_map[nid] = n
        else:
            # Merge links/tags/subtitle if new data is richer
            existing = node_map[nid]
            if not existing.get("subtitle") and n.get("subtitle"):
                existing["subtitle"] = n["subtitle"]
            if n.get("tags"):
                merged_tags = list(dict.fromkeys(existing.get("tags", []) + n["tags"]))
                existing["tags"] = merged_tags[:8]
            if n.get("links"):
                existing.setdefault("links", {}).update(n["links"])
            if n.get("meta"):
                existing.setdefault("meta", {}).update(n["meta"])

    edge_map: Dict[str, Dict[str, Any]] = {}
    for e in edges:
        if e["source"] == e["target"]:
            continue
        if e["source"] not in node_map or e["target"] not in node_map:
            continue
        eid = e["id"]
        if eid not in edge_map:
            edge_map[eid] = e
    return {"nodes": list(node_map.values()), "edges": list(edge_map.values())}


def resolve_url_seed(url: str) -> Dict[str, Any]:
    cache_key = f"ytdlp_url_v2:{url}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "playlist_items": "1",
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info and "entries" in info and info["entries"]:
            info = info["entries"][0]

    raw_title = (info or {}).get("track") or (info or {}).get("title") or ""
    artist = (
        (info or {}).get("artist")
        or (info or {}).get("creator")
        or (info or {}).get("uploader")
        or ""
    )
    album = (info or {}).get("album") or ""
    # YouTube Music auto-generated channels end with " - Topic"
    if artist.endswith(" - Topic"):
        artist = artist[: -len(" - Topic")].strip()

    parsed_artist, parsed_title = _split_artist_title(raw_title)
    if parsed_artist:
        # Always drop the "Artist - " prefix from the track title
        raw_title = parsed_title
        if not (info or {}).get("artist"):
            artist = parsed_artist
    else:
        raw_title = _clean_title(raw_title)

    result = {
        "url": url,
        "webpage_url": (info or {}).get("webpage_url") or url,
        "extractor": (info or {}).get("extractor_key") or "",
        "artist": artist,
        "title": raw_title,
        "album": album,
        "tags": (info or {}).get("tags") or [],
    }
    cache_set(cache_key, result, ttl=86400 * 7)
    return result


def search_seed(query: str) -> Dict[str, Any]:
    q = query.strip()
    url_info: Optional[Dict[str, Any]] = None
    search_artist: Optional[str] = None
    search_title: str = q

    if URL_RE.match(q):
        try:
            url_info = resolve_url_seed(q)
            search_artist = url_info.get("artist") or None
            search_title = url_info.get("title") or q
        except Exception as e:
            return {"candidates": [], "url_info": None, "error": f"Could not parse URL: {e}"}
    else:
        parsed_artist, parsed_title = _split_artist_title(q)
        if parsed_artist:
            search_artist = parsed_artist
            search_title = parsed_title

    candidates: List[Dict[str, Any]] = []

    # 1. If we have both artist and title, prioritize recording search first
    if search_artist and search_title:
        rec_q = f'recording:"{search_title}" AND artist:"{search_artist}"'
        rec_data = fetch_json(
            _mb_url("recording", {"query": rec_q, "limit": 6}), is_musicbrainz=True
        )
        if not rec_data.get("recordings"):
            # Fallback to looser unquoted search
            loose_q = f"recording:({search_title}) AND artist:({search_artist})"
            rec_data = fetch_json(
                _mb_url("recording", {"query": loose_q, "limit": 6}), is_musicbrainz=True
            )
        for rec in rec_data.get("recordings", []):
            ac = "".join(
                (c.get("name", "") + c.get("joinphrase", ""))
                for c in rec.get("artist-credit", [])
            )
            rel_titles = list(dict.fromkeys(r.get("title", "") for r in rec.get("releases", []) if r.get("title")))
            on_str = f' — on "{rel_titles[0]}"' if rel_titles else ""
            links = {}
            if url_info:
                ext = url_info.get("extractor", "").lower()
                key = "youtube" if "youtube" in ext else "bandcamp" if "bandcamp" in ext else "soundcloud" if "soundcloud" in ext else "source"
                links[key] = url_info.get("webpage_url", q)
            candidates.append(
                _make_node(
                    f"recording:{rec['id']}",
                    "recording",
                    rec["id"],
                    rec.get("title", ""),
                    subtitle=(f"Track by {ac}" if ac else "Track") + on_str,
                    tags=_extract_tags(rec),
                    links=links,
                    score=rec.get("score"),
                    meta={"artist_credit": ac},
                )
            )

        # Also search the artist directly so user can seed from the artist
        art_data = fetch_json(
            _mb_url("artist", {"query": f'artist:"{search_artist}"', "limit": 4}),
            is_musicbrainz=True,
        )
        for art in art_data.get("artists", []):
            candidates.append(
                _make_node(
                    f"artist:{art['id']}",
                    "artist",
                    art["id"],
                    art.get("name", ""),
                    subtitle=art.get("disambiguation") or art.get("type") or "Artist",
                    tags=_extract_tags(art),
                    score=art.get("score"),
                )
            )
    else:
        # General query: search artists, recordings, and release-groups
        art_data = fetch_json(
            _mb_url("artist", {"query": q, "limit": 6}), is_musicbrainz=True
        )
        for art in art_data.get("artists", []):
            candidates.append(
                _make_node(
                    f"artist:{art['id']}",
                    "artist",
                    art["id"],
                    art.get("name", ""),
                    subtitle=art.get("disambiguation") or art.get("type") or "Artist",
                    tags=_extract_tags(art),
                    score=art.get("score"),
                )
            )

        rec_data = fetch_json(
            _mb_url("recording", {"query": q, "limit": 5}), is_musicbrainz=True
        )
        for rec in rec_data.get("recordings", []):
            ac = "".join(
                (c.get("name", "") + c.get("joinphrase", ""))
                for c in rec.get("artist-credit", [])
            )
            candidates.append(
                _make_node(
                    f"recording:{rec['id']}",
                    "recording",
                    rec["id"],
                    rec.get("title", ""),
                    subtitle=f"Track by {ac}" if ac else "Track",
                    tags=_extract_tags(rec),
                    score=rec.get("score"),
                    meta={"artist_credit": ac},
                )
            )

        rg_data = fetch_json(
            _mb_url("release-group", {"query": q, "limit": 4}), is_musicbrainz=True
        )
        for rg in rg_data.get("release-groups", []):
            ac = "".join(
                (c.get("name", "") + c.get("joinphrase", ""))
                for c in rg.get("artist-credit", [])
            )
            rtype = rg.get("primary-type") or "Release"
            candidates.append(
                _make_node(
                    f"release:{rg['id']}",
                    "release",
                    rg["id"],
                    rg.get("title", ""),
                    subtitle=f"{rtype} by {ac}" if ac else rtype,
                    tags=_extract_tags(rg),
                    score=rg.get("score"),
                    meta={"artist_credit": ac, "first_release_date": rg.get("first-release-date", "")},
                )
            )

    return {"candidates": candidates, "url_info": url_info}


def _artist_labelmates(mbid: str, limit: int = 8) -> List[Tuple[Dict[str, Any], str]]:
    """Find a handful of labelmates for an artist via their primary record label(s)."""
    results: List[Tuple[Dict[str, Any], str]] = []
    try:
        rel_data = fetch_json(
            _mb_url("release", {"artist": mbid, "inc": "labels", "limit": 15}),
            is_musicbrainz=True,
        )
    except Exception:
        return results

    label_ids: List[Tuple[str, str]] = []
    seen_l = set()
    skip_labels = {"[no label]", "not on label", "self-released", "distrokid", "tunecore", "cd baby"}
    for rel in rel_data.get("releases", []):
        for li in rel.get("label-info", []):
            lbl = li.get("label")
            if not lbl or not lbl.get("id"):
                continue
            lname = lbl.get("name", "")
            if lname.lower() in skip_labels or lbl["id"] in seen_l:
                continue
            seen_l.add(lbl["id"])
            label_ids.append((lbl["id"], lname))
            if len(label_ids) >= 2:
                break
        if len(label_ids) >= 2:
            break

    seen_a = {mbid}
    for lid, lname in label_ids:
        try:
            lrels = fetch_json(
                _mb_url("release", {"label": lid, "inc": "artist-credits", "limit": 25}),
                is_musicbrainz=True,
            )
            for rel in lrels.get("releases", []):
                for c in rel.get("artist-credit", []):
                    a = c.get("artist")
                    if not a or a["id"] in seen_a:
                        continue
                    if a.get("name", "").lower() == "various artists":
                        continue
                    seen_a.add(a["id"])
                    results.append((a, lname))
                    if len(results) >= limit:
                        return results
        except Exception:
            continue
    return results


def expand_artist(mbid: str, mode: str = "discover") -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    center_id = f"artist:{mbid}"

    # Fetch base artist info with relations
    inc = "artist-rels+url-rels+tags+aliases"
    if mode in ("credits", "discover"):
        inc += "+recording-rels"
    art = fetch_json(_mb_url(f"artist/{mbid}", {"inc": inc}), is_musicbrainz=True)

    art_name = art.get("name", "Unknown Artist")
    art_tags = _extract_tags(art, limit=8)
    art_links = _extract_links_from_rels(art.get("relations", []))
    nodes.append(
        _make_node(
            center_id,
            "artist",
            mbid,
            art_name,
            subtitle=art.get("disambiguation") or art.get("type") or "Artist",
            tags=art_tags,
            links=art_links,
            meta={"country": art.get("country", "")},
        )
    )

    if mode == "discover":
        # Direct Artist -> NEW Artist discovery (no 40-track self-catalog clutter!)
        # 1. Artist-to-artist relations (band members, collabs, aliases — skip trivia & same-name stubs)
        center_norm = _norm_name(art_name)
        for rel in art.get("relations", []):
            target_art = rel.get("artist")
            if not target_art or target_art["id"] == mbid:
                continue
            rel_type = rel.get("type", "related")
            if rel_type.lower() in SKIP_ARTIST_RELS:
                continue
            if _norm_name(target_art.get("name", "")) == center_norm:
                continue
            tid = f"artist:{target_art['id']}"
            nodes.append(
                _make_node(
                    tid,
                    "artist",
                    target_art["id"],
                    target_art.get("name", ""),
                    subtitle=target_art.get("disambiguation") or rel_type.title(),
                    meta={"preview_query": target_art.get("name", "")},
                )
            )
            edges.append(_make_edge(center_id, tid, rel_type.replace(" ", "_"), "hard", rel_type))

        # 2. Collaborators, producers, and remixers from this artist's recordings (direct artist->artist edges!)
        rec_browse = fetch_json(
            _mb_url(
                "recording",
                {
                    "artist": mbid,
                    "inc": "artist-credits+artist-rels",
                    "limit": 30,
                },
            ),
            is_musicbrainz=True,
        )
        collab_count = 0
        seen_collabs = {mbid}
        for rec in rec_browse.get("recordings", []):
            rec_title = rec.get("title", "")
            for c in rec.get("artist-credit", []):
                oa = c.get("artist")
                if not oa or oa["id"] in seen_collabs:
                    continue
                seen_collabs.add(oa["id"])
                oaid = f"artist:{oa['id']}"
                nodes.append(
                    _make_node(
                        oaid,
                        "artist",
                        oa["id"],
                        oa.get("name", ""),
                        subtitle=f'Collaborated on "{rec_title}"',
                        meta={"preview_query": f"{oa.get('name', '')} {rec_title}", "via_track": rec_title},
                    )
                )
                edges.append(
                    _make_edge(center_id, oaid, "collaborator", "hard", f'featured/collab on "{rec_title}"')
                )
                collab_count += 1
            for r in rec.get("relations", []):
                ra = r.get("artist")
                if not ra or ra["id"] in seen_collabs:
                    continue
                rtype = r.get("type", "credit")
                # Prioritize creative roles (remixer, producer, vocal, writer) over pure studio mastering if many
                seen_collabs.add(ra["id"])
                raid = f"artist:{ra['id']}"
                nodes.append(
                    _make_node(
                        raid,
                        "artist",
                        ra["id"],
                        ra.get("name", ""),
                        subtitle=f'{rtype.title()} on "{rec_title}"',
                        meta={"preview_query": f"{ra.get('name', '')}", "via_track": rec_title},
                    )
                )
                edges.append(
                    _make_edge(center_id, raid, rtype.replace(" ", "_"), "hard", f'{rtype} on "{rec_title}"')
                )
                collab_count += 1
            if collab_count >= 12:
                break

        # 3. Labelmates (direct artist -> labelmate artist)
        for lm_art, lname in _artist_labelmates(mbid, limit=6):
            if lm_art["id"] in seen_collabs:
                continue
            seen_collabs.add(lm_art["id"])
            lmid = f"artist:{lm_art['id']}"
            nodes.append(
                _make_node(
                    lmid,
                    "artist",
                    lm_art["id"],
                    lm_art.get("name", ""),
                    subtitle=f"Labelmate on {lname}",
                    meta={"preview_query": lm_art.get("name", "")},
                )
            )
            edges.append(
                _make_edge(center_id, lmid, "labelmate", "label", f"both released on {lname}")
            )

        # 4. ListenBrainz Contemporary Scene Peers
        try:
            lb_url = f"{LB_SIMILAR_BASE}?{urllib.parse.urlencode({'artist_mbids': mbid, 'algorithm': LB_ALGO})}"
            lb_resp = fetch_json(lb_url, is_musicbrainz=False, ttl=86400 * 7)
            if isinstance(lb_resp, list):
                for peer in lb_resp[:10]:
                    pmbid = peer.get("artist_mbid")
                    if not pmbid or pmbid in seen_collabs:
                        continue
                    seen_collabs.add(pmbid)
                    pid = f"artist:{pmbid}"
                    score = peer.get("score")
                    nodes.append(
                        _make_node(
                            pid,
                            "artist",
                            pmbid,
                            peer.get("name", "Unknown"),
                            subtitle="Scene peer (ListenBrainz)",
                            score=score,
                            meta={"preview_query": peer.get("name", "")},
                        )
                    )
                    edges.append(
                        _make_edge(
                            center_id,
                            pid,
                            "scene_peer",
                            "soft",
                            f"listener overlap (score {score})" if score is not None else "scene peer",
                            weight=float(score or 1),
                        )
                    )
        except Exception:
            pass

        # Never emit a separate duplicate-MBID artist with the exact same name as center
        nodes = [
            n for n in nodes
            if n["id"] == center_id or n["type"] != "artist" or _norm_name(n["label"]) != center_norm
        ]
        return _dedupe_graph(nodes, edges)

    if mode == "credits":
        # 1. Artist-to-artist relations (members, collabs, aliases)
        for rel in art.get("relations", []):
            target_art = rel.get("artist")
            if not target_art:
                continue
            tid = f"artist:{target_art['id']}"
            rel_type = rel.get("type", "related")
            direction = rel.get("direction", "forward")
            nodes.append(
                _make_node(
                    tid,
                    "artist",
                    target_art["id"],
                    target_art.get("name", ""),
                    subtitle=target_art.get("disambiguation") or "Artist",
                )
            )
            detail = f"{rel_type} ({direction})"
            edges.append(_make_edge(center_id, tid, rel_type.replace(" ", "_"), "hard", detail))

        # 2. Recordings this artist produced / remixed / featured on / engineered
        rec_rels = [r for r in art.get("relations", []) if r.get("recording")]
        seen_recs = set()
        for rel in rec_rels[:30]:
            rec = rel["recording"]
            rid = f"recording:{rec['id']}"
            rel_type = rel.get("type", "worked_on")
            attrs = rel.get("attributes") or []
            detail = rel_type + (f" ({', '.join(attrs)})" if attrs else "")
            if rid not in seen_recs:
                seen_recs.add(rid)
                nodes.append(
                    _make_node(
                        rid,
                        "recording",
                        rec["id"],
                        rec.get("title", ""),
                        subtitle=f"Credit: {detail}",
                    )
                )
            edges.append(_make_edge(center_id, rid, rel_type.replace(" ", "_"), "hard", detail))

        # 3. Browse this artist's own recordings to pull featured artists, producers, remixers
        rec_browse = fetch_json(
            _mb_url(
                "recording",
                {
                    "artist": mbid,
                    "inc": "artist-credits+artist-rels+recording-rels",
                    "limit": 25,
                },
            ),
            is_musicbrainz=True,
        )
        added_collabs = 0
        for rec in rec_browse.get("recordings", []):
            rid = f"recording:{rec['id']}"
            rec_title = rec.get("title", "")
            credits = rec.get("artist-credit", [])
            other_artists = [
                c["artist"]
                for c in credits
                if c.get("artist") and c["artist"]["id"] != mbid
            ]
            rel_artists = [
                (r.get("type", "credit"), r["artist"], r.get("attributes") or [])
                for r in rec.get("relations", [])
                if r.get("artist") and r["artist"]["id"] != mbid
            ]
            sample_rels = [
                (r.get("type", "related"), r["recording"])
                for r in rec.get("relations", [])
                if r.get("recording")
            ]

            if not (other_artists or rel_artists or sample_rels):
                continue

            ac_str = "".join(
                (c.get("name", "") + c.get("joinphrase", "")) for c in credits
            )
            nodes.append(
                _make_node(
                    rid,
                    "recording",
                    rec["id"],
                    rec_title,
                    subtitle=f"Track by {ac_str}" if ac_str else "Track",
                    meta={"artist_credit": ac_str},
                )
            )
            edges.append(_make_edge(center_id, rid, "performed", "hard", f"performed '{rec_title}'"))

            for oa in other_artists:
                oaid = f"artist:{oa['id']}"
                nodes.append(
                    _make_node(
                        oaid,
                        "artist",
                        oa["id"],
                        oa.get("name", ""),
                        subtitle=oa.get("disambiguation") or "Collaborator",
                    )
                )
                edges.append(
                    _make_edge(rid, oaid, "featured_artist", "hard", f"credited on '{rec_title}'")
                )
                added_collabs += 1

            for rtype, ra, attrs in rel_artists:
                raid = f"artist:{ra['id']}"
                detail = rtype + (f" ({', '.join(attrs)})" if attrs else "")
                nodes.append(
                    _make_node(
                        raid,
                        "artist",
                        ra["id"],
                        ra.get("name", ""),
                        subtitle=ra.get("disambiguation") or rtype.title(),
                    )
                )
                edges.append(
                    _make_edge(rid, raid, rtype.replace(" ", "_"), "hard", f"{detail} on '{rec_title}'")
                )
                added_collabs += 1

            for rtype, srec in sample_rels:
                srid = f"recording:{srec['id']}"
                layer = "sample" if "sample" in rtype.lower() else "hard"
                nodes.append(
                    _make_node(
                        srid,
                        "recording",
                        srec["id"],
                        srec.get("title", ""),
                        subtitle=f"Linked via {rtype}",
                    )
                )
                edges.append(
                    _make_edge(rid, srid, rtype.replace(" ", "_"), layer, f"{rtype} ({rec_title})")
                )

            if added_collabs >= 35:
                break

    elif mode == "releases":
        rg_data = fetch_json(
            _mb_url("release-group", {"artist": mbid, "limit": 18}),
            is_musicbrainz=True,
        )
        for rg in rg_data.get("release-groups", []):
            rgid = f"release:{rg['id']}"
            rtype = rg.get("primary-type") or "Release"
            date = rg.get("first-release-date") or ""
            sub = f"{rtype} ({date[:4]})" if date else rtype
            nodes.append(
                _make_node(
                    rgid,
                    "release",
                    rg["id"],
                    rg.get("title", ""),
                    subtitle=sub,
                    meta={"artist_credit": art_name, "first_release_date": date},
                )
            )
            edges.append(_make_edge(center_id, rgid, "released", "hard", sub))

        rel_data = fetch_json(
            _mb_url("release", {"artist": mbid, "inc": "labels", "limit": 25}),
            is_musicbrainz=True,
        )
        seen_labels = set()
        for rel in rel_data.get("releases", []):
            for li in rel.get("label-info", []):
                lbl = li.get("label")
                if not lbl or not lbl.get("id"):
                    continue
                lname = lbl.get("name", "")
                if lname.lower() in ("[no label]", "not on label"):
                    continue
                lid = f"label:{lbl['id']}"
                if lid not in seen_labels:
                    seen_labels.add(lid)
                    nodes.append(
                        _make_node(
                            lid,
                            "label",
                            lbl["id"],
                            lname,
                            subtitle=lbl.get("disambiguation") or "Record Label",
                        )
                    )
                    edges.append(
                        _make_edge(center_id, lid, "released_on", "label", f"released on {lname}")
                    )

    elif mode == "peers":
        # 1. ListenBrainz Similar Artists (collaborative filtering on MBIDs)
        lb_peers: List[Dict[str, Any]] = []
        try:
            lb_url = f"{LB_SIMILAR_BASE}?{urllib.parse.urlencode({'artist_mbids': mbid, 'algorithm': LB_ALGO})}"
            lb_resp = fetch_json(lb_url, is_musicbrainz=False, ttl=86400 * 7)
            if isinstance(lb_resp, list):
                lb_peers = lb_resp
        except Exception:
            lb_peers = []

        for peer in lb_peers[:15]:
            pmbid = peer.get("artist_mbid")
            if not pmbid or pmbid == mbid:
                continue
            pid = f"artist:{pmbid}"
            score = peer.get("score")
            nodes.append(
                _make_node(
                    pid,
                    "artist",
                    pmbid,
                    peer.get("name", "Unknown"),
                    subtitle="Contemporary scene peer (ListenBrainz)",
                    score=score,
                )
            )
            edges.append(
                _make_edge(
                    center_id,
                    pid,
                    "scene_peer",
                    "soft",
                    f"listener overlap (score {score})" if score is not None else "listener overlap",
                    weight=float(score or 1),
                )
            )

        # 2. Supplement with MusicBrainz tag neighbors if ListenBrainz was sparse
        specific_tags = [t for t in art_tags if t.lower() not in GENERIC_TAGS]
        if len(lb_peers) < 6 and specific_tags:
            top_tags = specific_tags[:2]
            tag_query = " AND ".join(f'tag:"{t}"' for t in top_tags)
            try:
                tag_data = fetch_json(
                    _mb_url("artist", {"query": tag_query, "limit": 12}),
                    is_musicbrainz=True,
                )
                for ta in tag_data.get("artists", []):
                    if ta["id"] == mbid:
                        continue
                    tid = f"artist:{ta['id']}"
                    nodes.append(
                        _make_node(
                            tid,
                            "artist",
                            ta["id"],
                            ta.get("name", ""),
                            subtitle=f"Tag match: {', '.join(top_tags)}",
                            tags=_extract_tags(ta),
                        )
                    )
                    edges.append(
                        _make_edge(
                            center_id,
                            tid,
                            "shared_tag",
                            "soft",
                            f"shared tags: {', '.join(top_tags)}",
                        )
                    )
            except Exception:
                pass

    return _dedupe_graph(nodes, edges)


def expand_recording(mbid: str) -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    center_id = f"recording:{mbid}"

    rec = fetch_json(
        _mb_url(
            f"recording/{mbid}",
            {
                "inc": "artist-credits+artist-rels+recording-rels+work-rels+url-rels+releases+release-groups+tags"
            },
        ),
        is_musicbrainz=True,
    )
    title = rec.get("title", "Unknown Track")
    credits = rec.get("artist-credit", [])
    ac_str = "".join((c.get("name", "") + c.get("joinphrase", "")) for c in credits)
    links = _extract_links_from_rels(rec.get("relations", []))

    nodes.append(
        _make_node(
            center_id,
            "recording",
            mbid,
            title,
            subtitle=f"Track by {ac_str}" if ac_str else "Track",
            tags=_extract_tags(rec),
            links=links,
            meta={"artist_credit": ac_str},
        )
    )

    # Credited artists
    for c in credits:
        a = c.get("artist")
        if not a:
            continue
        aid = f"artist:{a['id']}"
        nodes.append(
            _make_node(
                aid,
                "artist",
                a["id"],
                a.get("name", ""),
                subtitle=a.get("disambiguation") or "Artist",
            )
        )
        edges.append(_make_edge(center_id, aid, "performed_by", "hard", f"performed by {a.get('name', '')}"))

    # Producers, remixers, mixers, vocalists, samples, and linked works
    work_ids: List[str] = []
    for rel in rec.get("relations", []):
        if rel.get("artist"):
            a = rel["artist"]
            aid = f"artist:{a['id']}"
            rtype = rel.get("type", "credit")
            attrs = rel.get("attributes") or []
            detail = rtype + (f" ({', '.join(attrs)})" if attrs else "")
            nodes.append(
                _make_node(
                    aid,
                    "artist",
                    a["id"],
                    a.get("name", ""),
                    subtitle=a.get("disambiguation") or rtype.title(),
                )
            )
            edges.append(_make_edge(center_id, aid, rtype.replace(" ", "_"), "hard", detail))
        elif rel.get("recording"):
            other = rel["recording"]
            oid = f"recording:{other['id']}"
            rtype = rel.get("type", "related")
            direction = rel.get("direction", "forward")
            layer = "sample" if "sample" in rtype.lower() else "hard"
            nodes.append(
                _make_node(
                    oid,
                    "recording",
                    other["id"],
                    other.get("title", ""),
                    subtitle=f"{rtype} ({direction})",
                )
            )
            edges.append(
                _make_edge(center_id, oid, rtype.replace(" ", "_"), layer, f"{rtype} ({direction})")
            )
        elif rel.get("work") and rel["work"].get("id"):
            work_ids.append(rel["work"]["id"])

    # Follow linked MusicBrainz Works for writers/composers/lyricists and other versions
    for wid in work_ids[:2]:
        try:
            work = fetch_json(
                _mb_url(f"work/{wid}", {"inc": "artist-rels+recording-rels"}),
                is_musicbrainz=True,
            )
            for wrel in work.get("relations", []):
                if wrel.get("artist"):
                    a = wrel["artist"]
                    aid = f"artist:{a['id']}"
                    rtype = wrel.get("type", "writer")
                    nodes.append(
                        _make_node(
                            aid,
                            "artist",
                            a["id"],
                            a.get("name", ""),
                            subtitle=a.get("disambiguation") or rtype.title(),
                        )
                    )
                    edges.append(
                        _make_edge(center_id, aid, rtype.replace(" ", "_"), "hard", f"{rtype} (work credit)")
                    )
                elif wrel.get("recording") and wrel["recording"].get("id") != mbid:
                    orec = wrel["recording"]
                    oid = f"recording:{orec['id']}"
                    nodes.append(
                        _make_node(
                            oid,
                            "recording",
                            orec["id"],
                            orec.get("title", ""),
                            subtitle="Alternate version / remix / cover",
                        )
                    )
                    edges.append(
                        _make_edge(center_id, oid, "other_version", "hard", "shares musical work")
                    )
        except Exception:
            pass

    # Parent releases (release-groups)
    seen_rg_ids = set()
    for rel in rec.get("releases", []):
        rg = rel.get("release-group")
        if not rg or not rg.get("id") or rg["id"] in seen_rg_ids:
            continue
        seen_rg_ids.add(rg["id"])
        rtitle = rg.get("title") or rel.get("title", "")
        rgid = f"release:{rg['id']}"
        date = rg.get("first-release-date") or rel.get("date") or ""
        rtype = rg.get("primary-type") or "Release"
        nodes.append(
            _make_node(
                rgid,
                "release",
                rg["id"],
                rtitle,
                subtitle=f"{rtype} ({date[:4]})" if date else rtype,
                meta={"artist_credit": ac_str},
            )
        )
        edges.append(_make_edge(center_id, rgid, "on_release", "hard", f"appears on '{rtitle}'"))
        if len(seen_rg_ids) >= 4:
            break

    # ListenBrainz Similar Recordings (soft track-level peers)
    try:
        lb_url = f"{LB_SIMILAR_REC_BASE}?{urllib.parse.urlencode({'recording_mbids': mbid, 'algorithm': LB_ALGO})}"
        lb_recs = fetch_json(lb_url, is_musicbrainz=False, ttl=86400 * 7)
        if isinstance(lb_recs, list):
            for srec in lb_recs[:10]:
                smbid = srec.get("recording_mbid")
                if not smbid or smbid == mbid:
                    continue
                sid = f"recording:{smbid}"
                sartist = srec.get("artist_credit_name") or ""
                stitle = srec.get("recording_name") or "Unknown Track"
                score = srec.get("score")
                nodes.append(
                    _make_node(
                        sid,
                        "recording",
                        smbid,
                        stitle,
                        subtitle=f"Similar track by {sartist}" if sartist else "Similar track (ListenBrainz)",
                        score=score,
                        meta={"artist_credit": sartist},
                    )
                )
                edges.append(
                    _make_edge(
                        center_id,
                        sid,
                        "similar_track",
                        "soft",
                        f"listener overlap (score {score})" if score is not None else "similar track",
                        weight=float(score or 1),
                    )
                )
    except Exception:
        pass

    # If the recording only yielded its own artist(s) (e.g. self-produced track) and few/no new discoveries,
    # automatically branch 1 hop via the primary artist in "discover" mode so a track seed ALWAYS gives new music!
    other_discovery_nodes = [
        n for n in nodes if n["id"] != center_id and n["type"] == "artist"
    ]
    similar_track_nodes = [
        e for e in edges if e["relation"] == "similar_track"
    ]
    if len(other_discovery_nodes) <= 1 and len(similar_track_nodes) < 3 and credits:
        primary_artist = next((c.get("artist") for c in credits if c.get("artist")), None)
        if primary_artist and primary_artist.get("id"):
            try:
                disc = expand_artist(primary_artist["id"], mode="discover")
                nodes.extend(disc.get("nodes", []))
                edges.extend(disc.get("edges", []))
            except Exception:
                pass

    return _dedupe_graph(nodes, edges)


def expand_release(mbid: str) -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    center_id = f"release:{mbid}"

    rg = fetch_json(
        _mb_url(f"release-group/{mbid}", {"inc": "artist-credits+releases+tags+url-rels"}),
        is_musicbrainz=True,
    )
    title = rg.get("title", "Unknown Release")
    credits = rg.get("artist-credit", [])
    ac_str = "".join((c.get("name", "") + c.get("joinphrase", "")) for c in credits)
    rtype = rg.get("primary-type") or "Release"
    date = rg.get("first-release-date") or ""

    nodes.append(
        _make_node(
            center_id,
            "release",
            mbid,
            title,
            subtitle=f"{rtype} by {ac_str} ({date[:4]})" if date else f"{rtype} by {ac_str}",
            tags=_extract_tags(rg),
            links=_extract_links_from_rels(rg.get("relations", [])),
            meta={"artist_credit": ac_str, "first_release_date": date},
        )
    )

    for c in credits:
        a = c.get("artist")
        if not a:
            continue
        aid = f"artist:{a['id']}"
        nodes.append(
            _make_node(aid, "artist", a["id"], a.get("name", ""), subtitle="Artist")
        )
        edges.append(_make_edge(center_id, aid, "by_artist", "hard", f"by {a.get('name', '')}"))

    # Pick the first official release to inspect tracks + labels
    releases = rg.get("releases", [])
    official = [r for r in releases if r.get("status") == "Official"] or releases
    if official:
        first_rel_id = official[0]["id"]
        rel_detail = fetch_json(
            _mb_url(
                f"release/{first_rel_id}",
                {"inc": "recordings+artist-credits+labels+recording-level-rels+artist-rels"},
            ),
            is_musicbrainz=True,
        )
        for li in rel_detail.get("label-info", []):
            lbl = li.get("label")
            if not lbl or not lbl.get("id"):
                continue
            lname = lbl.get("name", "")
            if lname.lower() in ("[no label]", "not on label"):
                continue
            lid = f"label:{lbl['id']}"
            nodes.append(_make_node(lid, "label", lbl["id"], lname, subtitle="Record Label"))
            edges.append(_make_edge(center_id, lid, "released_on", "label", f"released on {lname}"))

        track_count = 0
        for media in rel_detail.get("media", []):
            for tr in media.get("tracks", []):
                rec = tr.get("recording")
                if not rec:
                    continue
                rid = f"recording:{rec['id']}"
                tac = "".join(
                    (c.get("name", "") + c.get("joinphrase", ""))
                    for c in (rec.get("artist-credit") or tr.get("artist-credit") or credits)
                )
                nodes.append(
                    _make_node(
                        rid,
                        "recording",
                        rec["id"],
                        rec.get("title", tr.get("title", "")),
                        subtitle=f"Track by {tac}" if tac else "Track",
                        meta={"artist_credit": tac},
                    )
                )
                edges.append(_make_edge(center_id, rid, "contains_track", "hard", f"track {tr.get('number', '')}"))
                track_count += 1
                if track_count >= 20:
                    break
            if track_count >= 20:
                break

    return _dedupe_graph(nodes, edges)


def expand_label(mbid: str) -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    center_id = f"label:{mbid}"

    lbl = fetch_json(
        _mb_url(f"label/{mbid}", {"inc": "url-rels+tags"}), is_musicbrainz=True
    )
    lname = lbl.get("name", "Unknown Label")
    nodes.append(
        _make_node(
            center_id,
            "label",
            mbid,
            lname,
            subtitle=lbl.get("disambiguation") or "Record Label",
            tags=_extract_tags(lbl),
            links=_extract_links_from_rels(lbl.get("relations", [])),
        )
    )

    rel_data = fetch_json(
        _mb_url("release", {"label": mbid, "inc": "artist-credits", "limit": 35}),
        is_musicbrainz=True,
    )
    seen_artists = set()
    for rel in rel_data.get("releases", []):
        for c in rel.get("artist-credit", []):
            a = c.get("artist")
            if not a or a["id"] in seen_artists:
                continue
            if a.get("name", "").lower() == "various artists":
                continue
            seen_artists.add(a["id"])
            aid = f"artist:{a['id']}"
            nodes.append(
                _make_node(
                    aid,
                    "artist",
                    a["id"],
                    a.get("name", ""),
                    subtitle=f"Labelmate on {lname}",
                )
            )
            edges.append(
                _make_edge(
                    center_id,
                    aid,
                    "labelmate",
                    "label",
                    f"released '{rel.get('title', '')}' on {lname}",
                )
            )
            if len(seen_artists) >= 22:
                break
        if len(seen_artists) >= 22:
            break

    return _dedupe_graph(nodes, edges)


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def resolve_artwork(
    node_type: str, mbid: str, name: str, artist: str = ""
) -> Optional[str]:
    cache_key = f"art_v1:{node_type}:{mbid}:{name.lower()}:{artist.lower()}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached or None

    img_url: Optional[str] = None

    # 1. For releases, try MusicBrainz Cover Art Archive first
    if node_type == "release" and mbid:
        try:
            caa = fetch_json(
                f"https://coverartarchive.org/release-group/{mbid}",
                is_musicbrainz=False,
                ttl=86400 * 30,
                timeout=8.0,
            )
            images = caa.get("images") or []
            front = next((i for i in images if i.get("front")), images[0] if images else None)
            if front:
                thumbs = front.get("thumbnails") or {}
                img_url = thumbs.get("250") or thumbs.get("small") or front.get("image")
        except Exception:
            img_url = None

    # 2. Deezer public search fallback (zero API key, great indie/electronic coverage)
    if not img_url and name.strip():
        try:
            if node_type == "artist":
                url = f"https://api.deezer.com/search/artist?limit=3&q={urllib.parse.quote(name)}"
                data = fetch_json(url, is_musicbrainz=False, ttl=86400 * 30, timeout=8.0)
                target_norm = _norm_name(name)
                for item in data.get("data", []):
                    cand_norm = _norm_name(item.get("name", ""))
                    if cand_norm == target_norm or (
                        target_norm and (target_norm in cand_norm or cand_norm in target_norm)
                    ):
                        pic = item.get("picture_medium") or item.get("picture")
                        if pic and "images/artist//" not in pic:
                            img_url = pic
                            break
            elif node_type == "release":
                q = f"{artist} {name}".strip() if artist else name
                url = f"https://api.deezer.com/search/album?limit=3&q={urllib.parse.quote(q)}"
                data = fetch_json(url, is_musicbrainz=False, ttl=86400 * 30, timeout=8.0)
                target_norm = _norm_name(name)
                for item in data.get("data", []):
                    cand_norm = _norm_name(item.get("title", ""))
                    if target_norm in cand_norm or cand_norm in target_norm:
                        img_url = item.get("cover_medium") or item.get("cover")
                        if img_url:
                            break
            elif node_type == "recording":
                q = f"{artist} {name}".strip() if artist else name
                url = f"https://api.deezer.com/search/track?limit=3&q={urllib.parse.quote(q)}"
                data = fetch_json(url, is_musicbrainz=False, ttl=86400 * 30, timeout=8.0)
                items = data.get("data", [])
                if items:
                    alb = items[0].get("album") or {}
                    img_url = alb.get("cover_medium") or alb.get("cover")
        except Exception:
            img_url = None

    cache_set(cache_key, img_url or "", ttl=86400 * 30)
    return img_url


def _resolve_artist_mbid(name_or_mbid: str) -> Optional[Tuple[str, str]]:
    s = name_or_mbid.strip()
    if re.fullmatch(r"[0-9a-fA-F-]{36}", s):
        art = fetch_json(_mb_url(f"artist/{s}", {}), is_musicbrainz=True)
        return art["id"], art.get("name", s)
    data = fetch_json(
        _mb_url("artist", {"query": f'artist:"{s}"', "limit": 3}),
        is_musicbrainz=True,
    )
    artists = data.get("artists") or []
    if not artists:
        data = fetch_json(_mb_url("artist", {"query": s, "limit": 3}), is_musicbrainz=True)
        artists = data.get("artists") or []
    if not artists:
        return None
    best = artists[0]
    return best["id"], best.get("name", s)


def find_artist_path(artist_a: str, artist_b: str, max_hops: int = 3) -> Dict[str, Any]:
    res_a = _resolve_artist_mbid(artist_a)
    res_b = _resolve_artist_mbid(artist_b)
    if not res_a:
        return {"found": False, "error": f'Could not find artist "{artist_a}"'}
    if not res_b:
        return {"found": False, "error": f'Could not find artist "{artist_b}"'}

    mbid_a, name_a = res_a
    mbid_b, name_b = res_b
    id_a = f"artist:{mbid_a}"
    id_b = f"artist:{mbid_b}"

    if mbid_a == mbid_b:
        return {"found": False, "error": f'"{name_a}" and "{name_b}" are the same artist.'}

    # Expand both endpoints in discover mode
    graph_a = expand_artist(mbid_a, mode="discover")
    graph_b = expand_artist(mbid_b, mode="discover")

    all_nodes: Dict[str, Dict[str, Any]] = {}
    all_edges: Dict[str, Dict[str, Any]] = {}
    adj: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def ingest(g: Dict[str, Any]) -> None:
        for n in g.get("nodes", []):
            if n["id"] not in all_nodes:
                all_nodes[n["id"]] = n
        for e in g.get("edges", []):
            all_edges[e["id"]] = e
            adj.setdefault(e["source"], {})[e["target"]] = e
            adj.setdefault(e["target"], {})[e["source"]] = e

    ingest(graph_a)
    ingest(graph_b)

    def build_result(paths_ids: List[List[str]], hops: int) -> Dict[str, Any]:
        keep_nodes = set()
        keep_edges = set()
        path_labels: List[List[str]] = []
        for p in paths_ids:
            path_labels.append([all_nodes[nid]["label"] for nid in p if nid in all_nodes])
            for nid in p:
                keep_nodes.add(nid)
            for i in range(len(p) - 1):
                e = adj.get(p[i], {}).get(p[i + 1])
                if e:
                    keep_edges.add(e["id"])
        return {
            "found": True,
            "hops": hops,
            "artist_a": name_a,
            "artist_b": name_b,
            "paths": path_labels,
            "path_node_ids": list(keep_nodes),
            "path_edge_ids": list(keep_edges),
            "nodes": [all_nodes[nid] for nid in keep_nodes if nid in all_nodes],
            "edges": [all_edges[eid] for eid in keep_edges if eid in all_edges],
        }

    # 1-hop check: direct connection between A and B
    if id_b in adj.get(id_a, {}):
        return build_result([[id_a, id_b]], hops=1)

    # 2-hop check: shared bridge artist(s) between A and B
    neighbors_a = set(adj.get(id_a, {}).keys()) - {id_a}
    neighbors_b = set(adj.get(id_b, {}).keys()) - {id_b}
    bridges = [nid for nid in (neighbors_a & neighbors_b) if nid.startswith("artist:")]
    if bridges:
        # Sort bridges so hard-link bridges come before soft-link bridges
        def bridge_rank(nid: str) -> int:
            ea = adj[id_a][nid]
            eb = adj[id_b][nid]
            score = 0
            if ea["layer"] == "hard":
                score -= 2
            elif ea["layer"] == "label":
                score -= 1
            if eb["layer"] == "hard":
                score -= 2
            elif eb["layer"] == "label":
                score -= 1
            return score

        bridges.sort(key=bridge_rank)
        paths_2 = [[id_a, b, id_b] for b in bridges[:6]]
        return build_result(paths_2, hops=2)

    # 3-hop check: expand top 4 neighbors of A and look for intersection with B's neighbors
    if max_hops >= 3 and neighbors_a and neighbors_b:
        # Prioritize hard collaborators/labelmates, then highest-weight scene peers
        cand_a = [nid for nid in neighbors_a if nid.startswith("artist:")]
        cand_a.sort(
            key=lambda nid: (
                0 if adj[id_a][nid]["layer"] == "hard" else 1 if adj[id_a][nid]["layer"] == "label" else 2,
                -float(adj[id_a][nid].get("weight") or 1),
            )
        )
        found_3: List[List[str]] = []
        for mid_id in cand_a[:4]:
            mid_mbid = mid_id.split(":", 1)[1]
            try:
                g_mid = expand_artist(mid_mbid, mode="discover")
                ingest(g_mid)
            except Exception:
                continue
            mid_neighbors = set(adj.get(mid_id, {}).keys()) - {id_a, mid_id}
            hits = [nid for nid in (mid_neighbors & neighbors_b) if nid.startswith("artist:")]
            for h in hits[:3]:
                found_3.append([id_a, mid_id, h, id_b])
            if len(found_3) >= 4:
                break

        if found_3:
            return build_result(found_3[:4], hops=3)

    return {
        "found": False,
        "artist_a": name_a,
        "artist_b": name_b,
        "error": f'No link found between "{name_a}" and "{name_b}" within {max_hops} hops.',
    }


def resolve_artist_taste(name: str) -> Dict[str, Any]:
    """Return an artist's biggest hit + 30s MP3 preview URL from Deezer (zero API key)."""
    q = (name or "").strip()
    if not q:
        return {"found": False}

    # 1. Resolve Deezer artist ID (long cache)
    id_key = f"deezer_artist_id_v1:{q.lower()}"
    deezer_id = cache_get(id_key)
    if deezer_id is None:
        try:
            url = f"https://api.deezer.com/search/artist?limit=5&q={urllib.parse.quote(q)}"
            data = fetch_json(url, is_musicbrainz=False, ttl=86400 * 30, timeout=8.0)
            target_norm = _norm_name(q)
            found_id = ""
            for item in data.get("data", []):
                cand_norm = _norm_name(item.get("name", ""))
                if cand_norm == target_norm:
                    found_id = str(item["id"])
                    break
            if not found_id:
                for item in data.get("data", []):
                    cand_norm = _norm_name(item.get("name", ""))
                    if target_norm and (target_norm in cand_norm or cand_norm in target_norm):
                        found_id = str(item["id"])
                        break
            deezer_id = found_id
            cache_set(id_key, deezer_id, ttl=86400 * 30)
        except Exception:
            return {"found": False}

    if not deezer_id:
        return {"found": False}

    # 2. Fetch top tracks (short 15-min cache because Deezer preview MP3 tokens expire)
    try:
        top_url = f"https://api.deezer.com/artist/{deezer_id}/top?limit=5"
        top_data = fetch_json(top_url, is_musicbrainz=False, ttl=900, timeout=8.0)
        for tr in top_data.get("data", []):
            prev = tr.get("preview")
            if prev:
                alb = tr.get("album") or {}
                return {
                    "found": True,
                    "artist": (tr.get("artist") or {}).get("name") or q,
                    "track_title": tr.get("title") or "",
                    "album_title": alb.get("title") or "",
                    "cover": alb.get("cover_medium") or alb.get("cover") or "",
                    "preview_url": prev,
                    "deezer_link": tr.get("link") or "",
                }
    except Exception:
        pass
    return {"found": False}


def resolve_preview(query: str, url: Optional[str] = None) -> Dict[str, Any]:
    q_enc = urllib.parse.quote(query)
    links = {
        "ytmusic_search": f"https://music.youtube.com/search?q={q_enc}",
        "bandcamp_search": f"https://bandcamp.com/search?q={q_enc}",
        "soundcloud_search": f"https://soundcloud.com/search?q={q_enc}",
        "whosampled_search": f"https://www.whosampled.com/search/?q={q_enc}",
    }

    embed_url: Optional[str] = None
    source: Optional[str] = None
    external_url: Optional[str] = url

    if url:
        low = url.lower()
        if "soundcloud.com" in low:
            embed_url = f"https://w.soundcloud.com/player/?url={urllib.parse.quote(url, safe='')}&color=%23ff5500&auto_play=false&visual=false"
            source = "soundcloud"
        elif "youtube.com/watch" in low or "music.youtube.com/watch" in low or "youtu.be/" in low:
            vid = None
            if "youtu.be/" in low:
                vid = url.split("youtu.be/", 1)[1].split("?")[0].split("&")[0]
            else:
                parsed = urllib.parse.urlparse(url)
                vid = urllib.parse.parse_qs(parsed.query).get("v", [None])[0]
            if vid:
                embed_url = f"https://www.youtube.com/embed/{vid}"
                source = "youtube"

    if not embed_url and query.strip():
        cache_key = f"ytsearch1:{query.strip().lower()}"
        vid = cache_get(cache_key)
        if vid is None:
            opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "extract_flat": True,
                "default_search": "ytsearch1",
            }
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(f"ytsearch1:{query}", download=False)
                    entries = (info or {}).get("entries") or []
                    if entries and entries[0].get("id"):
                        vid = entries[0]["id"]
                        cache_set(cache_key, vid, ttl=86400 * 14)
            except Exception:
                vid = None
        if vid:
            embed_url = f"https://www.youtube.com/embed/{vid}"
            source = "youtube"
            external_url = external_url or f"https://music.youtube.com/watch?v={vid}"

    return {
        "embed_url": embed_url,
        "source": source,
        "external_url": external_url,
        "links": links,
    }
