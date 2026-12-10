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
import winreg
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from dotenv import load_dotenv
from version import APP_VERSION

try:
    from pypresence import Presence
except Exception:
    Presence = None


def resource_path(filename: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, filename)


APP_DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Dusk")
os.makedirs(APP_DATA_DIR, exist_ok=True)
LOCAL_DIR = os.path.join(APP_DATA_DIR, "local")
os.makedirs(LOCAL_DIR, exist_ok=True)
CACHE_DIR = os.path.join(APP_DATA_DIR, "cache")
os.makedirs(CACHE_DIR, exist_ok=True)
ENV_PATH = os.path.join(APP_DATA_DIR, ".env")

if not os.path.exists(ENV_PATH) and os.path.exists(".env"):
    shutil.copy(".env", ENV_PATH)

load_dotenv(ENV_PATH)

app = FastAPI()
_static_dir = resource_path("static")
if os.path.isdir(_static_dir):
    app.mount("/static", StaticFiles(directory=_static_dir), name="static")

LIBRARY_PATH = os.path.join(APP_DATA_DIR, "library.json")
_storage_lock = threading.Lock()

_ytmusic = None
_ytmusic_lock = threading.Lock()
_yt_dlp_mod = None
_sp_id = ""
_sp_secret = ""


def get_ytmusic():
    global _ytmusic
    if _ytmusic is None:
        with _ytmusic_lock:
            if _ytmusic is None:
                from ytmusicapi import YTMusic
                _ytmusic = YTMusic()
    return _ytmusic


def get_ytdlp():
    global _yt_dlp_mod
    if _yt_dlp_mod is None:
        import yt_dlp as _mod
        _yt_dlp_mod = _mod
    return _yt_dlp_mod


def get_spotify():
    global sp
    if sp is None and _sp_id and _sp_secret:
        try:
            import spotipy
            from spotipy.oauth2 import SpotifyClientCredentials
            sp = spotipy.Spotify(auth_manager=SpotifyClientCredentials(
                client_id=_sp_id, client_secret=_sp_secret
            ))
        except Exception:
            sp = None
    return sp

STREAM_CACHE = {}
_stream_cache_lock = threading.Lock()
CACHE_TTL = 1800
STREAM_CACHE_MAX = 500


def _stream_cache_get(key: str, now: float):
    if not key:
        return None
    with _stream_cache_lock:
        entry = STREAM_CACHE.get(key)
        if entry and (now - entry[1] < CACHE_TTL):
            return entry[0]
        if entry:
            STREAM_CACHE.pop(key, None)
    return None


def _stream_cache_set(key: str, url: str, now: float):
    if not key or not url:
        return
    with _stream_cache_lock:
        if len(STREAM_CACHE) >= STREAM_CACHE_MAX:
            expired = [k for k, v in STREAM_CACHE.items() if now - v[1] >= CACHE_TTL]
            for k in expired:
                STREAM_CACHE.pop(k, None)
            if len(STREAM_CACHE) >= STREAM_CACHE_MAX:
                oldest_key = min(STREAM_CACHE, key=lambda k: STREAM_CACHE[k][1])
                STREAM_CACHE.pop(oldest_key, None)
        STREAM_CACHE[key] = (url, now)


def _stream_cache_clear():
    with _stream_cache_lock:
        STREAM_CACHE.clear()


sp = None
sc_oauth_token = ""
github_repo = ""
discord_client_id = ""

_rpc_lock = threading.Lock()
_rpc_client = None
_rpc_connected_id = ""
_rpc_event = threading.Event()
_rpc_pending_lock = threading.Lock()
_rpc_pending_payload = None
_rpc_worker_started = False


def close_discord_rpc():
    global _rpc_client, _rpc_connected_id
    with _rpc_lock:
        if _rpc_client:
            try:
                _rpc_client.clear()
                _rpc_client.close()
            except Exception:
                pass
        _rpc_client = None
        _rpc_connected_id = ""


def init_integrations():
    global sp, _sp_id, _sp_secret, sc_oauth_token, github_repo, discord_client_id
    load_dotenv(ENV_PATH, override=True)
    _sp_id = (os.getenv("SPOTIPY_CLIENT_ID") or "").strip()
    _sp_secret = (os.getenv("SPOTIPY_CLIENT_SECRET") or "").strip()
    sc_oauth_token = (os.getenv("SOUNDCLOUD_OAUTH_TOKEN") or "").strip()
    github_repo = (os.getenv("GITHUB_REPO") or "nightveil017/dusk").strip()
    new_discord_id = (os.getenv("DISCORD_CLIENT_ID") or "").strip()

    if new_discord_id != discord_client_id:
        close_discord_rpc()
    discord_client_id = new_discord_id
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
    discord_client_id: str | None = None

class CacheDownloadPayload(BaseModel):
    cache_key: str
    video_id: str | None = None
    sc_url: str | None = None
    query: str | None = None

class ImportUrlPayload(BaseModel):
    url: str


class DiscordUpdatePayload(BaseModel):
    enabled: bool = True
    playing: bool = False
    title: str = ""
    artist: str = ""
    cover: str = ""
    duration: float = 0.0
    position: float = 0.0


def parse_version(v: str):
    nums = re.findall(r"\d+", v or "0")
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


def format_duration_sec(sec: int | float | None) -> str:
    if not sec or sec <= 0:
        return ""
    s = int(sec)
    return f"{s // 60}:{s % 60:02d}"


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
        artists = ", ".join([a["name"] for a in item.get("artists", []) if a.get("name")]) or "Неизвестен"
        album_obj = item.get("album")
        album_name = album_obj.get("name", "") if isinstance(album_obj, dict) else ""
        video_type = item.get("videoType", "")

        if filter_ai and is_ai_generated(title, artists, album_name, video_type):
            continue

        thumbs = item.get("thumbnail") or item.get("thumbnails") or []
        cover = thumbs[-1]["url"] if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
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
        with get_ytdlp().YoutubeDL(ydl_opts) as ydl:
            res = ydl.extract_info(f"scsearch{limit}:{q}", download=False)
            for e in (res.get("entries") or []):
                url = e.get("url") or e.get("webpage_url")
                if not url:
                    continue
                thumbs = e.get("thumbnails") or []
                cover = e.get("thumbnail") or (thumbs[-1]["url"] if thumbs else "")
                tracks.append({
                    "id": None,
                    "sc_url": url,
                    "title": e.get("title") or "Без названия",
                    "artist": e.get("uploader") or "SoundCloud",
                    "duration": format_duration_sec(e.get("duration")),
                    "cover": cover,
                    "source": "SoundCloud"
                })
    except Exception:
        pass
    return tracks


def search_spotify(q: str, limit: int = 6):
    client = get_spotify()
    if not client:
        return []
    tracks = []
    try:
        sp_res = client.search(q=q, type="track", limit=limit)
        for t in sp_res["tracks"]["items"]:
            artists = ", ".join([a["name"] for a in t["artists"]])
            cover = t["album"]["images"][0]["url"] if t["album"]["images"] else ""
            tracks.append({
                "id": None,
                "sc_url": None,
                "title": t["name"],
                "artist": artists,
                "duration": format_duration_sec((t.get("duration_ms") or 0) // 1000),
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
        "spotify_connected": bool(_sp_id and _sp_secret),
        "spotify_client_id": os.getenv("SPOTIPY_CLIENT_ID") or "",
        "soundcloud_has_token": bool(sc_oauth_token),
        "github_repo": github_repo,
        "discord_client_id": discord_client_id,
        "discord_available": Presence is not None,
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
    if payload.discord_client_id is not None:
        updates["DISCORD_CLIENT_ID"] = payload.discord_client_id.strip()

    if updates:
        save_env_values(updates)
        _stream_cache_clear()
        init_integrations()

    spotify_ok = False
    client = get_spotify()
    if client is not None:
        try:
            client.search(q="test", type="track", limit=1)
            spotify_ok = True
        except Exception:
            spotify_ok = False

    return {
        "spotify_connected": spotify_ok,
        "soundcloud_has_token": bool(sc_oauth_token),
        "github_repo": github_repo,
        "discord_client_id": discord_client_id,
    }


def _update_discord_worker(payload: DiscordUpdatePayload):
    global _rpc_client, _rpc_connected_id
    if Presence is None or not discord_client_id or not payload.enabled or not payload.title:
        close_discord_rpc()
        return

    with _rpc_lock:
        try:
            if _rpc_client is None or _rpc_connected_id != discord_client_id:
                if _rpc_client:
                    try:
                        _rpc_client.close()
                    except Exception:
                        pass
                client = Presence(discord_client_id)
                client.connect()
                _rpc_client = client
                _rpc_connected_id = discord_client_id

            details = payload.title[:125]
            artist_text = (payload.artist or "Dusk")[:110]
            state = artist_text if payload.playing else f"На паузе • {artist_text}"
            kwargs = {
                "details": details,
                "state": state[:125],
                "large_text": "Dusk",
            }
            if payload.cover and payload.cover.startswith(("http://", "https://")):
                kwargs["large_image"] = payload.cover
            if payload.playing and payload.duration > 1:
                now = int(time.time())
                start_ts = max(0, now - int(payload.position))
                kwargs["start"] = start_ts
                kwargs["end"] = start_ts + int(payload.duration)

            _rpc_client.update(**kwargs)
        except Exception:
            try:
                if _rpc_client:
                    _rpc_client.close()
            except Exception:
                pass
            _rpc_client = None
            _rpc_connected_id = ""


def _discord_worker_loop():
    global _rpc_pending_payload
    while True:
        _rpc_event.wait()
        _rpc_event.clear()
        with _rpc_pending_lock:
            payload = _rpc_pending_payload
            _rpc_pending_payload = None
        if payload is not None:
            _update_discord_worker(payload)


def _ensure_discord_worker():
    global _rpc_worker_started
    if not _rpc_worker_started:
        _rpc_worker_started = True
        threading.Thread(target=_discord_worker_loop, daemon=True).start()


@app.post("/api/discord/update")
def discord_update(payload: DiscordUpdatePayload):
    global _rpc_pending_payload
    _ensure_discord_worker()
    with _rpc_pending_lock:
        _rpc_pending_payload = payload
    _rpc_event.set()
    return {"ok": True}

def _pick_update_asset(assets: list):
    zip_asset = next(
        (a for a in assets if a.get("name", "").lower().endswith(".zip") and "update" in a.get("name", "").lower()),
        None,
    )
    if not zip_asset:
        zip_asset = next((a for a in assets if a.get("name", "").lower().endswith(".zip")), None)
    if zip_asset:
        return zip_asset
    exe_asset = next(
        (a for a in assets if a.get("name", "").lower().endswith(".exe") and "setup" in a.get("name", "").lower()),
        None,
    )
    return exe_asset or next((a for a in assets if a.get("name", "").lower().endswith(".exe")), None)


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
        asset = _pick_update_asset(data.get("assets") or [])

        return {
            "configured": True,
            "current_version": APP_VERSION,
            "latest_version": latest or APP_VERSION,
            "has_update": parse_version(latest) > parse_version(APP_VERSION),
            "download_url": asset.get("browser_download_url") if asset else None,
            "filename": asset.get("name") if asset else "Dusk_update.zip",
            "notes": (data.get("body") or "")[:600],
            "release_url": data.get("html_url"),
        }
    except Exception as e:
        return {"configured": True, "current_version": APP_VERSION, "has_update": False, "error": str(e)}


@app.get("/api/update/releases")
def list_releases():
    if not github_repo or "/" not in github_repo:
        return {"configured": False, "current_version": APP_VERSION, "releases": []}

    url = f"https://api.github.com/repos/{github_repo}/releases?per_page=20"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"Dusk/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            items = json.loads(resp.read().decode("utf-8"))

        cur_ver = parse_version(APP_VERSION)
        releases = []
        for rel in items:
            if rel.get("draft"):
                continue
            tag = (rel.get("tag_name") or "").strip()
            ver = tag.lstrip("vV")
            ver_t = parse_version(ver)
            asset = _pick_update_asset(rel.get("assets") or [])
            pub = (rel.get("published_at") or "")[:10]
            releases.append({
                "tag": tag or f"v{ver}",
                "version": ver,
                "name": rel.get("name") or tag or f"v{ver}",
                "date": pub,
                "body": (rel.get("body") or "").strip(),
                "html_url": rel.get("html_url") or "",
                "is_current": ver_t == cur_ver,
                "is_newer": ver_t > cur_ver,
                "download_url": asset.get("browser_download_url") if asset else None,
                "filename": asset.get("name") if asset else "Dusk_update.zip",
            })

        return {"configured": True, "current_version": APP_VERSION, "releases": releases}
    except Exception as e:
        return {"configured": True, "current_version": APP_VERSION, "releases": [], "error": str(e)}


@app.post("/api/update/install")
async def install_update(request: Request):
    data = await request.json()
    download_url = (data.get("download_url") or "").strip()
    filename = (data.get("filename") or "Dusk_update.zip").strip()

    if not download_url.startswith("https://github.com/"):
        raise HTTPException(status_code=400, detail="Разрешены загрузки только с github.com")

    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", filename)
    target = os.path.join(tempfile.gettempdir(), safe_name)

    try:
        req = urllib.request.Request(download_url, headers={"User-Agent": f"Dusk/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=90) as resp, open(target, "wb") as out:
            shutil.copyfileobj(resp, out)

        if safe_name.lower().endswith(".zip"):
            if not getattr(sys, "frozen", False):
                raise HTTPException(
                    status_code=400,
                    detail="Тихое автообновление работает только в установленном Dusk.exe (не из python desktop.py)",
                )
            exe_path = sys.executable
            app_dir = os.path.dirname(exe_path)
            ps_path = os.path.join(tempfile.gettempdir(), "dusk_apply_update.ps1")
            ps_script = (
                "Start-Sleep -Seconds 2\n"
                'Stop-Process -Name "Dusk" -Force -ErrorAction SilentlyContinue\n'
                "Start-Sleep -Milliseconds 500\n"
                f'Expand-Archive -LiteralPath "{target}" -DestinationPath "{app_dir}" -Force\n'
                f'Remove-Item -LiteralPath "{target}" -Force -ErrorAction SilentlyContinue\n'
                f'Start-Process -FilePath "{exe_path}" -WorkingDirectory "{app_dir}"\n'
                "Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue\n"
            )
            with open(ps_path, "w", encoding="utf-8-sig") as f:
                f.write(ps_script)

            subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", ps_path],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            subprocess.Popen([target], shell=False)

        close_discord_rpc()
        threading.Timer(0.4, lambda: os._exit(0)).start()
        return {"started": True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка скачивания: {e}")


AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "Dusk"


class AutostartPayload(BaseModel):
    enabled: bool


def _get_autostart_cmd() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    desktop_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "desktop.py")
    py_exe = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(py_exe):
        py_exe = sys.executable
    return f'"{py_exe}" "{desktop_py}"'


@app.get("/api/system/autostart")
def get_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as k:
            winreg.QueryValueEx(k, AUTOSTART_NAME)
            return {"enabled": True}
    except Exception:
        return {"enabled": False}


@app.post("/api/system/autostart")
def set_autostart(payload: AutostartPayload):
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH) as k:
            if payload.enabled:
                winreg.SetValueEx(k, AUTOSTART_NAME, 0, winreg.REG_SZ, _get_autostart_cmd())
            else:
                try:
                    winreg.DeleteValue(k, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return {"enabled": payload.enabled}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Не удалось изменить автозапуск: {e}")

@app.get("/api/img_proxy")
def img_proxy(url: str):
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid URL")
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Referer": "https://music.youtube.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            content_type = resp.headers.get("Content-Type", "image/jpeg")
            return Response(content=resp.read(), media_type=content_type)
    except Exception:
        raise HTTPException(status_code=404, detail="Image unavailable")


@app.get("/api/audio_proxy")
def audio_proxy(url: str, request: Request):
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid URL")

    headers = {"User-Agent": "Mozilla/5.0"}
    range_hdr = request.headers.get("range")
    if range_hdr:
        headers["Range"] = range_hdr

    try:
        req = urllib.request.Request(url, headers=headers)
        upstream = urllib.request.urlopen(req, timeout=15)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Audio proxy error: {e}")

    resp_headers = {
        "Access-Control-Allow-Origin": "*",
        "Accept-Ranges": "bytes",
    }
    for h in ("Content-Length", "Content-Range"):
        val = upstream.headers.get(h)
        if val:
            resp_headers[h] = val

    media_type = upstream.headers.get("Content-Type", "audio/mp4")
    status_code = getattr(upstream, "status", 200)

    def stream_chunks():
        try:
            while True:
                chunk = upstream.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                upstream.close()
            except Exception:
                pass

    return StreamingResponse(
        stream_chunks(),
        status_code=status_code,
        headers=resp_headers,
        media_type=media_type,
    )


def import_spotify_playlist(playlist_id: str):
    # 1. Через официальный Spotipy, если подключён
    client = get_spotify()
    if client is not None:
        try:
            pl = client.playlist(playlist_id)
            name = pl.get("name") or "Spotify Плейлист"
            tracks = []
            results = pl.get("tracks") or {}
            while results and len(tracks) < 200:
                for item in (results.get("items") or []):
                    t = item.get("track")
                    if not t or not t.get("name"):
                        continue
                    artists = ", ".join([a["name"] for a in (t.get("artists") or []) if a.get("name")]) or "Spotify"
                    imgs = (t.get("album") or {}).get("images") or []
                    tracks.append({
                        "id": None,
                        "sc_url": None,
                        "title": t["name"],
                        "artist": artists,
                        "duration": format_duration_sec((t.get("duration_ms") or 0) // 1000),
                        "cover": imgs[0]["url"] if imgs else "",
                        "source": "Spotify"
                    })
                results = client.next(results) if results.get("next") else None
            if tracks:
                return name, tracks
        except Exception:
            pass

    # 2. Без ключей — через публичную embed-страницу Spotify
    embed_url = f"https://open.spotify.com/embed/playlist/{playlist_id}"
    req = urllib.request.Request(embed_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode("utf-8", errors="ignore")

    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.DOTALL)
    if not m:
        raise HTTPException(status_code=422, detail="Плейлист Spotify приватный или недоступен. Сделай его публичным.")

    data = json.loads(m.group(1))
    entity = (
        data.get("props", {})
        .get("pageProps", {})
        .get("state", {})
        .get("data", {})
        .get("entity", {})
    )
    name = entity.get("name") or entity.get("title") or "Spotify Плейлист"
    sources = (entity.get("coverArt") or {}).get("sources") or []
    fallback_cover = sources[0].get("url", "") if sources else ""

    tracks = []
    for item in (entity.get("trackList") or []):
        title = item.get("title")
        if not title:
            continue
        artist = item.get("subtitle") or "Spotify"
        tracks.append({
            "id": None,
            "sc_url": None,
            "title": title,
            "artist": artist,
            "duration": format_duration_sec((item.get("duration") or 0) // 1000),
            "cover": fallback_cover,
            "source": "Spotify"
        })

    if not tracks:
        raise HTTPException(status_code=422, detail="Не удалось получить треки из плейлиста Spotify.")
    return name, tracks


def import_yt_playlist(url: str):
    m = re.search(r"[?&]list=([a-zA-Z0-9_-]+)", url)
    if m:
        pl_id = m.group(1)
        try:
            pl = get_ytmusic().get_playlist(pl_id, limit=200)
            name = pl.get("title") or "YT Music Плейлист"
            tracks = format_yt_tracks(pl.get("tracks") or [], filter_ai=False)
            if tracks:
                return name, tracks
        except Exception:
            pass

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "playlistend": 200,
        "socket_timeout": 12,
    }
    with get_ytdlp().YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        name = info.get("title") or "YouTube Плейлист"
        tracks = []
        for e in (info.get("entries") or []):
            vid = e.get("id")
            if not vid:
                continue
            thumbs = e.get("thumbnails") or []
            cover = e.get("thumbnail") or (thumbs[-1]["url"] if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
            tracks.append({
                "id": vid,
                "sc_url": None,
                "title": e.get("title") or "Без названия",
                "artist": e.get("uploader") or e.get("channel") or "YouTube",
                "duration": format_duration_sec(e.get("duration")),
                "cover": cover,
                "source": "YT Music"
            })
        if not tracks:
            raise HTTPException(status_code=422, detail="Плейлист пуст или закрыт настройками приватности.")
        return name, tracks


def import_soundcloud_playlist(url: str):
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "playlistend": 200,
        "socket_timeout": 12,
    }
    if sc_oauth_token:
        ydl_opts["http_headers"] = {"Cookie": f"oauth_token={sc_oauth_token}"}

    with get_ytdlp().YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        name = info.get("title") or "SoundCloud Плейлист"
        entries = info.get("entries") or ([info] if info.get("webpage_url") else [])
        tracks = []
        for e in entries:
            track_url = e.get("url") or e.get("webpage_url")
            if not track_url:
                continue
            thumbs = e.get("thumbnails") or []
            cover = e.get("thumbnail") or (thumbs[-1]["url"] if thumbs else "")
            tracks.append({
                "id": None,
                "sc_url": track_url,
                "title": e.get("title") or "Без названия",
                "artist": e.get("uploader") or "SoundCloud",
                "duration": format_duration_sec(e.get("duration")),
                "cover": cover,
                "source": "SoundCloud"
            })
        if not tracks:
            raise HTTPException(status_code=422, detail="Не удалось получить треки SoundCloud. Проверь, что плейлист открыт.")
        return name, tracks


@app.post("/api/import/url")
def import_playlist_url(payload: ImportUrlPayload):
    url = (payload.url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Вставь полную ссылку, начинающуюся с https://")

    try:
        sp_match = re.search(r"spotify\.com/(?:intl-[a-z]+/)?playlist/([a-zA-Z0-9]+)", url)
        if sp_match:
            name, tracks = import_spotify_playlist(sp_match.group(1))
            return {"name": name, "source": "Spotify", "tracks": tracks}

        if "youtube.com" in url or "youtu.be" in url:
            name, tracks = import_yt_playlist(url)
            return {"name": name, "source": "YT Music", "tracks": tracks}

        if "soundcloud.com" in url or "on.soundcloud.com" in url:
            name, tracks = import_soundcloud_playlist(url)
            return {"name": name, "source": "SoundCloud", "tracks": tracks}

        raise HTTPException(status_code=400, detail="Поддерживаются ссылки Spotify, YouTube Music и SoundCloud.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка импорта: {e}")

ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus", ".webm", ".wma"}
MAX_LOCAL_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB


@app.post("/api/local/upload")
async def upload_local_audio(request: Request, filename: str):
    safe = re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(filename)).strip()
    if not safe:
        raise HTTPException(status_code=400, detail="Некорректное имя файла")
    ext = os.path.splitext(safe)[1].lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise HTTPException(status_code=400, detail="Неподдерживаемый формат аудиофайла")
    target = os.path.join(LOCAL_DIR, safe)
    tmp_target = target + ".part"
    total = 0
    try:
        with open(tmp_target, "wb") as f:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_LOCAL_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Файл слишком большой (лимит 100 МБ)")
                f.write(chunk)
        if total == 0:
            raise HTTPException(status_code=400, detail="Пустой файл")
        os.replace(tmp_target, target)
    except HTTPException:
        if os.path.exists(tmp_target):
            try:
                os.remove(tmp_target)
            except Exception:
                pass
        raise
    except Exception as e:
        if os.path.exists(tmp_target):
            try:
                os.remove(tmp_target)
            except Exception:
                pass
        raise HTTPException(status_code=500, detail=f"Ошибка сохранения файла: {e}")
    return {"filename": safe}


@app.get("/api/local/file/{filename}")
def serve_local_audio(filename: str):
    safe = os.path.basename(filename)
    target = os.path.join(LOCAL_DIR, safe)
    if not os.path.exists(target):
        raise HTTPException(status_code=404, detail="Локальный файл не найден")
    return FileResponse(target)

@app.get("/api/cache/list")
def list_offline_cache():
    files = {}
    for name in os.listdir(CACHE_DIR):
        path = os.path.join(CACHE_DIR, name)
        if os.path.isfile(path) and not name.endswith(".part"):
            stem = os.path.splitext(name)[0]
            files[stem] = name
    return {"files": files}


@app.post("/api/cache/download")
def download_to_cache(payload: CacheDownloadPayload):
    safe_key = re.sub(r"[^a-zA-Z0-9_-]", "_", payload.cache_key or "")[:80]
    if not safe_key:
        raise HTTPException(status_code=400, detail="Некорректный ключ кэша")

    for name in os.listdir(CACHE_DIR):
        if os.path.splitext(name)[0] == safe_key and not name.endswith(".part"):
            return {"key": safe_key, "filename": name, "already": True}

    target_url = None
    is_sc = False
    if payload.sc_url:
        target_url = payload.sc_url
        is_sc = True
    elif payload.video_id:
        target_url = f"https://www.youtube.com/watch?v={payload.video_id}"
    elif payload.query:
        res = get_ytmusic().search(payload.query, filter="songs", limit=1) or get_ytmusic().search(payload.query, filter="videos", limit=1)
        if res:
            target_url = f"https://www.youtube.com/watch?v={res[0]['videoId']}"

    if not target_url:
        raise HTTPException(status_code=404, detail="Не удалось найти источник для скачивания")

    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": os.path.join(CACHE_DIR, f"{safe_key}.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 15,
    }
    if is_sc and sc_oauth_token:
        ydl_opts["http_headers"] = {"Cookie": f"oauth_token={sc_oauth_token}"}

    try:
        with get_ytdlp().YoutubeDL(ydl_opts) as ydl:
            ydl.download([target_url])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка скачивания: {e}")

    for name in os.listdir(CACHE_DIR):
        if os.path.splitext(name)[0] == safe_key and not name.endswith(".part"):
            return {"key": safe_key, "filename": name, "already": False}

    raise HTTPException(status_code=500, detail="Файл не сохранился в кэш")


@app.get("/api/cache/file/{filename}")
def serve_cache_audio(filename: str):
    safe = os.path.basename(filename)
    target = os.path.join(CACHE_DIR, safe)
    if not os.path.exists(target):
        raise HTTPException(status_code=404, detail="Кэш-файл не найден")
    return FileResponse(target)


@app.delete("/api/cache/item/{cache_key}")
def delete_cache_item(cache_key: str):
    safe_key = re.sub(r"[^a-zA-Z0-9_-]", "_", cache_key or "")[:80]
    removed = 0
    for name in os.listdir(CACHE_DIR):
        if os.path.splitext(name)[0] == safe_key:
            try:
                os.remove(os.path.join(CACHE_DIR, name))
                removed += 1
            except Exception:
                pass
    return {"removed": removed}


@app.delete("/api/cache/clear")
def clear_offline_cache():
    removed = 0
    for name in os.listdir(CACHE_DIR):
        try:
            os.remove(os.path.join(CACHE_DIR, name))
            removed += 1
        except Exception:
            pass
    return {"removed": removed}

class CachePrunePayload(BaseModel):
    max_mb: int = 500


@app.post("/api/cache/prune")
def prune_offline_cache(payload: CachePrunePayload):
    max_bytes = max(0, int(payload.max_mb)) * 1024 * 1024
    if max_bytes <= 0:
        return {"removed": 0, "size_bytes": get_cache_stats()["size_bytes"]}
    entries = []
    total_bytes = 0
    for name in os.listdir(CACHE_DIR):
        path = os.path.join(CACHE_DIR, name)
        if os.path.isfile(path) and not name.endswith(".part"):
            try:
                st = os.stat(path)
                entries.append((st.st_mtime, st.st_size, path))
                total_bytes += st.st_size
            except Exception:
                pass
    entries.sort(key=lambda x: x[0])
    removed = 0
    for _mtime, size, path in entries:
        if total_bytes <= max_bytes:
            break
        try:
            os.remove(path)
            total_bytes -= size
            removed += 1
        except Exception:
            pass
    return {"removed": removed, "size_bytes": total_bytes}


@app.get("/api/storage")
def get_library_storage():
    with _storage_lock:
        if not os.path.exists(LIBRARY_PATH):
            return {"data": {}}
        try:
            with open(LIBRARY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {"data": data if isinstance(data, dict) else {}}
        except Exception:
            return {"data": {}}


@app.post("/api/storage")
async def save_library_storage(request: Request):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Некорректный JSON")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Ожидается JSON-объект")
    with _storage_lock:
        existing = {}
        if os.path.exists(LIBRARY_PATH):
            try:
                with open(LIBRARY_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    existing = loaded
            except Exception:
                existing = {}
        existing.update(payload)
        tmp_path = LIBRARY_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False)
        os.replace(tmp_path, LIBRARY_PATH)
    return {"ok": True}


@app.get("/api/cache/stats")
def get_cache_stats():
    total_bytes = 0
    count = 0
    for name in os.listdir(CACHE_DIR):
        path = os.path.join(CACHE_DIR, name)
        if os.path.isfile(path) and not name.endswith(".part"):
            count += 1
            try:
                total_bytes += os.path.getsize(path)
            except Exception:
                pass
    return {"count": count, "size_bytes": total_bytes, "dir": APP_DATA_DIR}


@app.post("/api/system/open_data_dir")
def open_data_dir():
    try:
        os.startfile(APP_DATA_DIR)
        return {"ok": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Не удалось открыть папку: {e}")

@app.get("/api/home")
def home_feed():
    try:
        charts = get_ytmusic().get_charts(country="ZZ")
        raw_items = charts.get("songs", {}).get("items", [])[:25]
        if raw_items:
            return {"tracks": format_yt_tracks(raw_items, filter_ai=True)[:16]}
    except Exception:
        pass

    fallback = get_ytmusic().search("Top Global Hits", filter="songs", limit=25)
    return {"tracks": format_yt_tracks(fallback, filter_ai=True)[:16]}


@app.get("/api/recommend")
def recommend(video_id: str = None, artist: str = None):
    tracks = []
    if video_id:
        try:
            watch = get_ytmusic().get_watch_playlist(videoId=video_id, limit=20)
            raw = watch.get("tracks", [])[1:]
            tracks = format_yt_tracks(raw, filter_ai=True)
        except Exception:
            pass

    if not tracks and artist:
        res = get_ytmusic().search(artist, filter="songs", limit=15)
        tracks = format_yt_tracks(res, filter_ai=True)

    return {"tracks": tracks[:12]}


@app.get("/api/radio")
def track_radio(video_id: str = None, query: str = None):
    if not video_id and query:
        res = get_ytmusic().search(query, filter="songs", limit=1)
        if res:
            video_id = res[0].get("videoId")
    if not video_id:
        return {"tracks": []}

    try:
        watch = get_ytmusic().get_watch_playlist(videoId=video_id, limit=25)
        raw = watch.get("tracks", [])[1:]
        return {"tracks": format_yt_tracks(raw, filter_ai=True)[:18]}
    except Exception:
        return {"tracks": []}


@app.get("/api/lyrics")
def get_lyrics(video_id: str = None, title: str = None, artist: str = None, duration: float = None):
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

            if items:
                synced_items = [it for it in items if it.get("syncedLyrics")]
                if synced_items:
                    if duration and duration > 0:
                        synced_items.sort(
                            key=lambda it: abs(float(it.get("duration") or 0) - duration)
                        )
                    best = synced_items[0]
                    synced = best["syncedLyrics"]
                    plain = best.get("plainLyrics")
                else:
                    if duration and duration > 0:
                        items.sort(key=lambda it: abs(float(it.get("duration") or 0) - duration))
                    plain = items[0].get("plainLyrics")
        except Exception:
            pass

    if not synced and not plain and video_id:
        try:
            watch = get_ytmusic().get_watch_playlist(videoId=video_id)
            lyrics_id = watch.get("lyrics")
            if lyrics_id:
                data = get_ytmusic().get_lyrics(lyrics_id)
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
        f_yt = ex.submit(lambda: format_yt_tracks(get_ytmusic().search(q, filter="songs", limit=12), filter_ai=False)) if "yt" in enabled else None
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

    with get_ytdlp().YoutubeDL(ydl_opts) as ydl:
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
        cached_url = _stream_cache_get(sc_url, now)
        if cached_url:
            return {"stream_url": cached_url, "resolved_id": video_id, "cached": True}

        stream_url = None
        try:
            stream_url = extract_direct_stream(sc_url, is_soundcloud=True)
        except Exception:
            stream_url = None

        if stream_url and ".m3u8" not in stream_url:
            _stream_cache_set(sc_url, stream_url, now)
            return {"stream_url": stream_url, "resolved_id": None, "cached": False}

        if fallback_query:
            query = fallback_query
        else:
            raise HTTPException(status_code=422, detail="Трек SoundCloud доступен только в HLS или Go+")

    if not video_id and query:
        res = get_ytmusic().search(query, filter="songs", limit=1) or get_ytmusic().search(query, filter="videos", limit=1)
        if not res:
            raise HTTPException(status_code=404, detail="Трек не найден")
        video_id = res[0]["videoId"]

    cached_url = _stream_cache_get(video_id, now)
    if cached_url:
        return {"stream_url": cached_url, "resolved_id": video_id, "cached": True}

    target_url = f"https://www.youtube.com/watch?v={video_id}"
    stream_url = extract_direct_stream(target_url, is_soundcloud=False)
    _stream_cache_set(video_id, stream_url, now)
    return {"stream_url": stream_url, "resolved_id": video_id, "cached": False}

@app.get("/api/artist")
def get_artist_page(name: str = "", browse_id: str = None):
    ytm = get_ytmusic()
    artist_name = (name or "").split(",")[0].strip()
    search_avatar = ""
    if not browse_id and artist_name:
        try:
            found = ytm.search(artist_name, filter="artists", limit=1)
            if found:
                browse_id = found[0].get("browseId")
                f_thumbs = found[0].get("thumbnails") or []
                if f_thumbs:
                    search_avatar = f_thumbs[-1].get("url") or ""
        except Exception:
            pass

    if browse_id:
        try:
            data = ytm.get_artist(browse_id)
            thumbs = data.get("thumbnails") or []
            avatar = (thumbs[-1].get("url") if thumbs else "") or search_avatar
            raw_songs = (data.get("songs") or {}).get("results") or []
            tracks = format_yt_tracks(raw_songs, filter_ai=False)

            if len(tracks) < 8 and (data.get("name") or artist_name):
                extra = format_yt_tracks(
                    ytm.search(data.get("name") or artist_name, filter="songs", limit=15),
                    filter_ai=False
                )
                seen = {t["id"] for t in tracks if t.get("id")}
                for t in extra:
                    if t.get("id") not in seen:
                        tracks.append(t)
                        seen.add(t["id"])

            if not avatar and tracks:
                avatar = tracks[0].get("cover") or ""

            related = []
            for r in ((data.get("related") or {}).get("results") or [])[:10]:
                r_thumbs = r.get("thumbnails") or []
                related.append({
                    "name": r.get("title") or "",
                    "browse_id": r.get("browseId") or "",
                    "subscribers": r.get("subscribers") or "",
                    "avatar": r_thumbs[-1].get("url") if r_thumbs else ""
                })

            return {
                "name": data.get("name") or artist_name,
                "subscribers": data.get("subscribers") or "",
                "description": (data.get("description") or "")[:320],
                "avatar": avatar,
                "tracks": tracks[:20],
                "related": [r for r in related if r["name"]]
            }
        except Exception:
            pass

    res = ytm.search(artist_name, filter="songs", limit=15) if artist_name else []
    tracks = format_yt_tracks(res, filter_ai=False)
    return {
        "name": artist_name or "Исполнитель",
        "subscribers": "",
        "description": "",
        "avatar": search_avatar or (tracks[0]["cover"] if tracks else ""),
        "tracks": tracks,
        "related": []
    }