import os
import sys
import shutil
import re
import json
import time
import tempfile
import threading
import subprocess
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from dotenv import load_dotenv
from ytmusicapi import YTMusic
import yt_dlp
import spotipy
from spotipy.oauth2 import SpotifyClientCredentials

APP_VERSION = "0.1.0"


def resource_path(filename: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, filename)


APP_DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Dusk")
os.makedirs(APP_DATA_DIR, exist_ok=True)
ENV_PATH = os.path.join(APP_DATA_DIR, ".env")

if not os.path.exists(ENV_PATH) and os.path.exists(".env"):
    shutil.copy(".env", ENV_PATH)

load_dotenv(ENV_PATH)

app = FastAPI()
ytmusic = YTMusic()

STREAM_CACHE = {}
CACHE_TTL = 1800

sp = None
sc_oauth_token = ""
github_repo = ""


def init_integrations():
    global sp, sc_oauth_token, github_repo
    load_dotenv(ENV_PATH, override=True)
    sp_id = (os.getenv("SPOTIPY_CLIENT_ID") or "").strip()
    sp_secret = (os.getenv("SPOTIPY_CLIENT_SECRET") or "").strip()
    sc_oauth_token = (os.getenv("SOUNDCLOUD_OAUTH_TOKEN") or "").strip()
    github_repo = (os.getenv("GITHUB_REPO") or "").strip()

    sp = None
    if sp_id and sp_secret:
        try:
            sp = spotipy.Spotify(auth_manager=SpotifyClientCredentials(
                client_id=sp_id, client_secret=sp_secret
            ))
        except Exception:
            sp = None


def save_env_values(updates: dict):
    lines = []
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()

    remaining = dict(updates)
    new_lines = []
    for line in lines:
        stripped = line.strip()
        if "=" in stripped and not stripped.startswith("#"):
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                val = remaining.pop(key)
                if val is not None:
                    new_lines.append(f"{key}={val}")
                continue
        new_lines.append(line)

    for key, val in remaining.items():
        if val is not None:
            new_lines.append(f"{key}={val}")

    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")


init_integrations()


class IntegrationsUpdate(BaseModel):
    spotify_client_id: str | None = None
    spotify_client_secret: str | None = None
    soundcloud_token: str | None = None
    github_repo: str | None = None


class InstallUpdatePayload(BaseModel):
    download_url: str
    filename: str = "Dusk_Setup.exe"


def parse_version(v: str):
    nums = re.findall(r"\d+", v or "0")
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


AI_REGEX = re.compile(
    r"(\b(ai|ии|suno|udio|нейро|нейросеть|нейрокавер|нейромузыка|riffusion|musicgen|boomy|mubert|chatgpt)\b"
    r"|ai\s*(cover|version|remix|generated|song|music|voice)"
    r"|(ии|нейро)\s*(кавер|трек|музыка|версия))",
    re.IGNORECASE
)


def is_ai_generated(title: str, artist: str, album: str = "", video_type: str = "") -> bool:
    if video_type == "MUSIC_VIDEO_TYPE_UGC":
        return True
    text = f"{title} {artist} {album}"
    return bool(AI_REGEX.search(text))


def format_yt_tracks(items, filter_ai: bool = False):
    tracks = []
    for item in items:
        vid = item.get("videoId")
        if not vid:
            continue
        title = item.get("title", "Без названия")
        artists = ", ".join([a["name"] for a in item.get("artists", [])]) or "Неизвестен"
        album_obj = item.get("album")
        album_name = album_obj.get("name", "") if isinstance(album_obj, dict) else ""
        video_type = item.get("videoType", "")

        if filter_ai and is_ai_generated(title, artists, album_name, video_type):
            continue

        thumbs = item.get("thumbnail") or item.get("thumbnails") or []
        cover = thumbs[-1]["url"] if thumbs else ""
        tracks.append({
            "id": vid,
            "sc_url": None,
            "title": title,
            "artist": artists,
            "duration": item.get("duration") or item.get("length") or "",
            "cover": cover,
            "source": "YT Music"
        })
    return tracks


def search_soundcloud(q: str, limit: int = 6):
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "socket_timeout": 8,
    }
    if sc_oauth_token:
        ydl_opts["http_headers"] = {"Cookie": f"oauth_token={sc_oauth_token}"}

    tracks = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            res = ydl.extract_info(f"scsearch{limit}:{q}", download=False)
            for e in (res.get("entries") or []):
                url = e.get("url") or e.get("webpage_url")
                if not url:
                    continue
                dur_sec = int(e.get("duration") or 0)
                dur = f"{dur_sec // 60}:{dur_sec % 60:02d}" if dur_sec else ""
                thumbs = e.get("thumbnails") or []
                cover = e.get("thumbnail") or (thumbs[-1]["url"] if thumbs else "")
                tracks.append({
                    "id": None,
                    "sc_url": url,
                    "title": e.get("title") or "Без названия",
                    "artist": e.get("uploader") or "SoundCloud",
                    "duration": dur,
                    "cover": cover,
                    "source": "SoundCloud"
                })
    except Exception:
        pass
    return tracks


def search_spotify(q: str, limit: int = 6):
    if not sp:
        return []
    tracks = []
    try:
        sp_res = sp.search(q=q, type="track", limit=limit)
        for t in sp_res["tracks"]["items"]:
            artists = ", ".join([a["name"] for a in t["artists"]])
            cover = t["album"]["images"][0]["url"] if t["album"]["images"] else ""
            ms = t.get("duration_ms", 0) // 1000
            dur = f"{ms // 60}:{ms % 60:02d}" if ms else ""
            tracks.append({
                "id": None,
                "sc_url": None,
                "title": t["name"],
                "artist": artists,
                "duration": dur,
                "cover": cover,
                "source": "Spotify"
            })
    except Exception:
        pass
    return tracks


@app.get("/", response_class=HTMLResponse)
def index():
    with open(resource_path("index.html"), "r", encoding="utf-8") as f:
        return f.read()


@app.get("/api/integrations")
def get_integrations_status():
    return {
        "version": APP_VERSION,
        "spotify_connected": sp is not None,
        "spotify_client_id": os.getenv("SPOTIPY_CLIENT_ID") or "",
        "soundcloud_has_token": bool(sc_oauth_token),
        "github_repo": github_repo,
    }


@app.post("/api/integrations")
def update_integrations(payload: IntegrationsUpdate):
    updates = {}
    if payload.spotify_client_id is not None:
        updates["SPOTIPY_CLIENT_ID"] = payload.spotify_client_id.strip()
    if payload.spotify_client_secret is not None:
        updates["SPOTIPY_CLIENT_SECRET"] = payload.spotify_client_secret.strip()
    if payload.soundcloud_token is not None:
        updates["SOUNDCLOUD_OAUTH_TOKEN"] = payload.soundcloud_token.strip()
    if payload.github_repo is not None:
        updates["GITHUB_REPO"] = payload.github_repo.strip().strip("/")

    if updates:
        save_env_values(updates)
        STREAM_CACHE.clear()
        init_integrations()

    spotify_ok = False
    if sp is not None:
        try:
            sp.search(q="test", type="track", limit=1)
            spotify_ok = True
        except Exception:
            spotify_ok = False

    return {
        "spotify_connected": spotify_ok,
        "soundcloud_has_token": bool(sc_oauth_token),
        "github_repo": github_repo,
    }


@app.get("/api/update/check")
def check_update():
    if not github_repo or "/" not in github_repo:
        return {"configured": False, "current_version": APP_VERSION, "has_update": False}

    url = f"https://api.github.com/repos/{github_repo}/releases/latest"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"Dusk/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        latest = (data.get("tag_name") or "").lstrip("vV")
        assets = data.get("assets") or []
        exe_asset = next((a for a in assets if a.get("name", "").lower().endswith(".exe") and "setup" in a.get("name", "").lower()), None)
        if not exe_asset:
            exe_asset = next((a for a in assets if a.get("name", "").lower().endswith(".exe")), None)

        return {
            "configured": True,
            "current_version": APP_VERSION,
            "latest_version": latest or APP_VERSION,
            "has_update": parse_version(latest) > parse_version(APP_VERSION),
            "download_url": exe_asset.get("browser_download_url") if exe_asset else None,
            "filename": exe_asset.get("name") if exe_asset else "Dusk_Setup.exe",
            "notes": (data.get("body") or "")[:400],
            "release_url": data.get("html_url")
        }
    except Exception as e:
        return {"configured": True, "current_version": APP_VERSION, "has_update": False, "error": str(e)}


@app.post("/api/update/install")
def install_update(payload: InstallUpdatePayload):
    if not payload.download_url.startswith("https://github.com/"):
        raise HTTPException(status_code=400, detail="Разрешены загрузки только с github.com")

    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", payload.filename)
    target = os.path.join(tempfile.gettempdir(), safe_name)

    try:
        req = urllib.request.Request(payload.download_url, headers={"User-Agent": f"Dusk/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(target, "wb") as out:
            shutil.copyfileobj(resp, out)

        args = [target]
        if "setup" in safe_name.lower():
            args.extend(["/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"])

        subprocess.Popen(args, shell=False)
        threading.Timer(1.2, lambda: os._exit(0)).start()
        return {"started": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка скачивания: {e}")


@app.get("/api/img_proxy")
def img_proxy(url: str):
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid URL")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            content_type = resp.headers.get("Content-Type", "image/jpeg")
            return Response(content=resp.read(), media_type=content_type)
    except Exception:
        raise HTTPException(status_code=404, detail="Image unavailable")


@app.get("/api/home")
def home_feed():
    try:
        charts = ytmusic.get_charts(country="ZZ")
        raw_items = charts.get("songs", {}).get("items", [])[:25]
        if raw_items:
            return {"tracks": format_yt_tracks(raw_items, filter_ai=True)[:16]}
    except Exception:
        pass

    fallback = ytmusic.search("Top Global Hits", filter="songs", limit=25)
    return {"tracks": format_yt_tracks(fallback, filter_ai=True)[:16]}


@app.get("/api/recommend")
def recommend(video_id: str = None, artist: str = None):
    tracks = []
    if video_id:
        try:
            watch = ytmusic.get_watch_playlist(videoId=video_id, limit=20)
            raw = watch.get("tracks", [])[1:]
            tracks = format_yt_tracks(raw, filter_ai=True)
        except Exception:
            pass

    if not tracks and artist:
        res = ytmusic.search(artist, filter="songs", limit=15)
        tracks = format_yt_tracks(res, filter_ai=True)

    return {"tracks": tracks[:12]}


@app.get("/api/radio")
def track_radio(video_id: str = None, query: str = None):
    if not video_id and query:
        res = ytmusic.search(query, filter="songs", limit=1)
        if res:
            video_id = res[0].get("videoId")
    if not video_id:
        return {"tracks": []}

    try:
        watch = ytmusic.get_watch_playlist(videoId=video_id, limit=25)
        raw = watch.get("tracks", [])[1:]
        return {"tracks": format_yt_tracks(raw, filter_ai=True)[:18]}
    except Exception:
        return {"tracks": []}


@app.get("/api/lyrics")
def get_lyrics(video_id: str = None, title: str = None, artist: str = None):
    synced = None
    plain = None

    if title:
        try:
            clean_title = re.sub(r"\(.*?\)|\[.*?\]", "", title).strip()
            clean_artist = (artist or "").split(",")[0].strip()
            params = urllib.parse.urlencode({"track_name": clean_title, "artist_name": clean_artist})
            req = urllib.request.Request(
                f"https://lrclib.net/api/search?{params}",
                headers={"User-Agent": f"Dusk/{APP_VERSION}"}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                items = json.loads(resp.read().decode("utf-8"))
                for item in items:
                    if item.get("syncedLyrics"):
                        synced = item["syncedLyrics"]
                        plain = item.get("plainLyrics")
                        break
                if not synced and items:
                    plain = items[0].get("plainLyrics")
        except Exception:
            pass

    if not synced and not plain and video_id:
        try:
            watch = ytmusic.get_watch_playlist(videoId=video_id)
            lyrics_id = watch.get("lyrics")
            if lyrics_id:
                data = ytmusic.get_lyrics(lyrics_id)
                plain = data.get("lyrics") if data else None
        except Exception:
            pass

    return {"synced": synced, "plain": plain}


@app.get("/api/search")
def search(q: str, sources: str = "yt,sc,sp"):
    enabled = set(s.strip() for s in sources.split(",") if s.strip())
    if not enabled:
        enabled = {"yt"}

    with ThreadPoolExecutor(max_workers=3) as ex:
        f_yt = ex.submit(lambda: format_yt_tracks(ytmusic.search(q, filter="songs", limit=12), filter_ai=False)) if "yt" in enabled else None
        f_sc = ex.submit(search_soundcloud, q, 6) if "sc" in enabled else None
        f_sp = ex.submit(search_spotify, q, 6) if "sp" in enabled else None

        tracks = []
        if f_yt:
            tracks.extend(f_yt.result())
        if f_sc:
            tracks.extend(f_sc.result())
        if f_sp:
            tracks.extend(f_sp.result())

    return {"tracks": tracks}


def extract_direct_stream(target_url: str, is_soundcloud: bool = False):
    ydl_opts = {
        "format": (
            "bestaudio[protocol=https]/bestaudio[protocol=http]/bestaudio[ext=mp3]/bestaudio/best"
            if is_soundcloud
            else "bestaudio[ext=m4a]/bestaudio/best"
        ),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "cachedir": False,
        "socket_timeout": 10,
    }
    if is_soundcloud and sc_oauth_token:
        ydl_opts["http_headers"] = {"Cookie": f"oauth_token={sc_oauth_token}"}

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(target_url, download=False)
        if is_soundcloud:
            formats = info.get("formats") or []
            progressive = [
                f for f in formats
                if f.get("url") and f.get("protocol") in ("https", "http") and ".m3u8" not in f.get("url", "")
            ]
            if progressive:
                progressive.sort(key=lambda f: f.get("abr") or f.get("tbr") or 0, reverse=True)
                return progressive[0]["url"]
        return info.get("url")


@app.get("/api/stream")
def get_stream(video_id: str = None, query: str = None, sc_url: str = None, fallback_query: str = None):
    now = time.time()

    if sc_url:
        cached = STREAM_CACHE.get(sc_url)
        if cached and (now - cached[1] < CACHE_TTL):
            return {"stream_url": cached[0], "resolved_id": video_id, "cached": True}

        stream_url = None
        try:
            stream_url = extract_direct_stream(sc_url, is_soundcloud=True)
        except Exception:
            stream_url = None

        if stream_url and ".m3u8" not in stream_url:
            STREAM_CACHE[sc_url] = (stream_url, now)
            return {"stream_url": stream_url, "resolved_id": None, "cached": False}

        if fallback_query:
            query = fallback_query
        else:
            raise HTTPException(status_code=422, detail="Трек SoundCloud доступен только в HLS или Go+")

    if not video_id and query:
        res = ytmusic.search(query, filter="songs", limit=1) or ytmusic.search(query, filter="videos", limit=1)
        if not res:
            raise HTTPException(status_code=404, detail="Трек не найден")
        video_id = res[0]["videoId"]

    cached = STREAM_CACHE.get(video_id)
    if cached and (now - cached[1] < CACHE_TTL):
        return {"stream_url": cached[0], "resolved_id": video_id, "cached": True}

    target_url = f"https://www.youtube.com/watch?v={video_id}"
    stream_url = extract_direct_stream(target_url, is_soundcloud=False)
    STREAM_CACHE[video_id] = (stream_url, now)
    return {"stream_url": stream_url, "resolved_id": video_id, "cached": False}