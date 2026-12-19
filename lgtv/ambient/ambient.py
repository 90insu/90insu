#!/usr/bin/env python3
"""Ambient screen for an LG webOS TV, driven from your PC.

- Serves a full-screen page (clock, local weather, Spotify now-playing,
  a holiday or seasonal background clip) at http://<this PC>:8765/
- Watches the TV; when it has sat on the home screen for `idle_minutes`,
  opens that page in the TV's web browser.

Needs the key saved by ../lgtv_setup.py (~/.lgtv_client_key.json).

Usage:
    python3 ambient.py              # run (leave the window open)
    python3 ambient.py --now        # open the page on the TV right away, then keep watching
    python3 ambient.py --demo       # sample weather/music, no TV, for a preview at http://127.0.0.1:8765

Settings live in ~/.lgtv_ambient.json (created on first run).
"""
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import random
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = Path.home() / ".lgtv_ambient.json"
TV_KEY = Path.home() / ".lgtv_client_key.json"
CLIPS_DIR = HERE / "clips"
DEMO = "--demo" in sys.argv

DEFAULTS = {
    "config_version": 4,
    "port": 8765,
    "keep_awake_seconds": 60,         # nudge the TV this often while the ambient screen shows (0 = off)
    "idle_minutes": 1,                # LG's own screen saver starts after about 2 minutes
    "units": "fahrenheit",            # or "celsius"
    "spotify_client_id": "",          # from developer.spotify.com, see README
    "pexels_api_key": "",
    "lastfm_user": "",                # optional: Last.fm user name (works with Spotify Free, see README)
    "lastfm_api_key": "",             # optional: from last.fm/api/account/create             # optional, from pexels.com/api, for nature clips
    "location_override": "",          # optional "lat,lon" if IP location is wrong
    "wallpaper_dir": "",              # folder of your own images; when it has images they are the background
    "wallpaper_files": [],            # only these file names from that folder; empty = every image in it
    "wallpaper_minutes": 10,          # how often to switch to another image
    "background_mode": "holiday",     # "holiday" (holiday themes, else season), "season", or "weather"
    # foreground apps that count as "TV is idle"
    "idle_apps": ["com.webos.app.home", "com.webos.app.launcher", "com.webos.app.screensaver"],
}


def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        saved = json.loads(CONFIG.read_text(encoding="utf-8"))
        cfg.update(saved)
        if saved.get("config_version", 1) < 2:    # old default (5 min) lost to LG's 2-min screen saver
            if cfg.get("idle_minutes") == 5:
                cfg["idle_minutes"] = 1
            cfg["config_version"] = 2
            save_config(cfg)
        if saved.get("config_version", 1) < 3:    # wallpaper folder, first tried with one image
            if not saved.get("wallpaper_dir"):
                cfg["wallpaper_dir"] = str(Path.home() / "OneDrive" / "바탕 화면" / "TV_Wallpapers")
                cfg["wallpaper_files"] = ["Lea_3.png"]
            cfg["config_version"] = 3
            save_config(cfg)
        if saved.get("config_version", 1) < 4:    # Lea_3.png test worked: use the whole folder
            if [f.lower() for f in cfg.get("wallpaper_files") or []] == ["lea_3.png"]:
                cfg["wallpaper_files"] = []
            cfg["config_version"] = 4
            save_config(cfg)
    else:
        save_config(cfg)
        print(f"Created settings file {CONFIG}")
    return cfg


def save_config(cfg):
    CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        CONFIG.chmod(0o600)
    except OSError:
        pass


cfg = load_config()
cfg_lock = threading.Lock()


def http_json(url, data=None, headers=None, timeout=10):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": "lgtv-ambient/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None)


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    finally:
        s.close()


# ---------------------------------------------------------------- weather
WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Freezing fog",
       51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
       61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
       71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Rain showers",
       81: "Rain showers", 82: "Violent showers", 85: "Snow showers", 86: "Snow showers",
       95: "Thunderstorm", 96: "Thunderstorm, hail", 99: "Thunderstorm, hail"}


def scene_for(code, is_day):
    if code in (0, 1):
        return "clear-day" if is_day else "clear-night"
    if code in (2, 3):
        return "cloudy"
    if code in (45, 48):
        return "fog"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code >= 95:
        return "storm"
    return "rain"


_loc = None
_weather = {"at": 0, "data": None}


def locate():
    global _loc
    if _loc:
        return _loc
    if cfg.get("location_override"):
        lat, lon = (float(x) for x in cfg["location_override"].split(","))
        _loc = (lat, lon, "")
        return _loc
    for url, parse in (
        ("https://ipapi.co/json/", lambda j: (j["latitude"], j["longitude"], j.get("city", ""))),
        ("http://ip-api.com/json/", lambda j: (j["lat"], j["lon"], j.get("city", ""))),
    ):
        try:
            _, j = http_json(url)
            _loc = parse(j)
            print(f"Location from IP: {_loc[2]} ({_loc[0]:.2f}, {_loc[1]:.2f})")
            return _loc
        except Exception as e:
            print(f"  location lookup via {url} failed: {e}")
    return None


def get_weather():
    if DEMO:
        return {"temp": 54, "feels": 51, "high": 58, "low": 46, "desc": "Light rain",
                "scene": os.environ.get("DEMO_SCENE", "rain"), "place": "San Mateo"}
    if time.time() - _weather["at"] < 600 and _weather["data"]:
        return _weather["data"]
    loc = locate()
    if not loc:
        return None
    lat, lon, place = loc
    q = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto",
        "current": "temperature_2m,apparent_temperature,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min", "forecast_days": 1,
        "temperature_unit": cfg.get("units", "fahrenheit"),
    })
    try:
        _, j = http_json("https://api.open-meteo.com/v1/forecast?" + q)
        c, d = j["current"], j["daily"]
        code = int(c["weather_code"])
        _weather["data"] = {
            "temp": c["temperature_2m"], "feels": c["apparent_temperature"],
            "high": d["temperature_2m_max"][0], "low": d["temperature_2m_min"][0],
            "desc": WMO.get(code, "—"), "scene": scene_for(code, c["is_day"]), "place": place,
            "is_day": bool(c["is_day"]),
        }
        _weather["at"] = time.time()
    except Exception as e:
        print(f"  weather fetch failed: {e}")
    return _weather["data"]


# ---------------------------------------------------------------- spotify
REDIRECT = "http://127.0.0.1:{port}/callback"
SCOPES = "user-read-currently-playing user-read-playback-state"
_sp = {"verifier": None, "state": None, "access": None, "exp": 0}


def spotify_login_url():
    v = secrets.token_urlsafe(64)
    ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    _sp["verifier"], _sp["state"] = v, secrets.token_urlsafe(16)
    return "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "client_id": cfg["spotify_client_id"], "response_type": "code",
        "redirect_uri": REDIRECT.format(port=cfg["port"]), "scope": SCOPES,
        "code_challenge_method": "S256", "code_challenge": ch, "state": _sp["state"],
    })


def spotify_token(params):
    _, j = http_json("https://accounts.spotify.com/api/token",
                     data={"client_id": cfg["spotify_client_id"], **params})
    _sp["access"], _sp["exp"] = j["access_token"], time.time() + j.get("expires_in", 3600) - 60
    if j.get("refresh_token"):
        with cfg_lock:
            cfg["spotify_refresh_token"] = j["refresh_token"]
            save_config(cfg)


_sp_status = {"last": None}


def sp_status(msg):
    """Print Spotify's state to the console only when it changes."""
    if msg != _sp_status["last"]:
        print(f"  Spotify: {msg}")
        _sp_status["last"] = msg


def get_music():
    """Spotify first; Last.fm when Spotify is not set up or is refusing."""
    if DEMO:
        return spotify_music()
    m = spotify_music() if cfg.get("spotify_client_id") else None
    if m:
        return m
    if cfg.get("lastfm_user") and cfg.get("lastfm_api_key"):
        last = _sp_status["last"] or ""
        if not cfg.get("spotify_client_id") or "nothing playing" not in last:
            return lastfm_music()
    return None


_lf = {"last": None}
LASTFM_BLANK_ART = "2a96cbd8b46e442fc41c2b86b821562f"   # Last.fm's grey star placeholder


def lastfm_music():
    try:
        _, j = http_json("https://ws.audioscrobbler.com/2.0/?" + urllib.parse.urlencode({
            "method": "user.getrecenttracks", "user": cfg["lastfm_user"], "api_key": cfg["lastfm_api_key"],
            "format": "json", "limit": 1}))
        tracks = (j.get("recenttracks") or {}).get("track") or []
        t = tracks[0] if tracks else None
        if not t or (t.get("@attr") or {}).get("nowplaying") != "true":
            msg = "Last.fm: nothing playing right now"
            if msg != _lf["last"]:
                print(f"  {msg}")
                _lf["last"] = msg
            return None
        art = next((i["#text"] for i in reversed(t.get("image", [])) if i.get("#text")), "")
        if LASTFM_BLANK_ART in art:
            art = ""
        msg = f"Last.fm: playing \"{t.get('name', '')}\""
        if msg != _lf["last"]:
            print(f"  {msg}")
            _lf["last"] = msg
        return {"title": t.get("name", ""), "artist": (t.get("artist") or {}).get("#text", ""),
                "art": art, "playing": True, "progress": 0, "duration": 0}
    except Exception as e:
        msg = f"Last.fm error: {e}"
        if msg != _lf["last"]:
            print(f"  {msg}")
            _lf["last"] = msg
        return None


def spotify_music():
    if DEMO:
        return {"title": "Weightless", "artist": "Marconi Union", "art": "", "playing": True,
                "progress": 95_000, "duration": 480_000}
    if not cfg.get("spotify_client_id"):
        sp_status(f"not set up (no spotify_client_id in {CONFIG})")
        return None
    if not cfg.get("spotify_refresh_token"):
        sp_status(f"not logged in yet; open http://127.0.0.1:{cfg['port']}/spotify on this PC")
        return None
    try:
        if time.time() > _sp["exp"]:
            try:
                spotify_token({"grant_type": "refresh_token", "refresh_token": cfg["spotify_refresh_token"]})
            except urllib.error.HTTPError as e:
                sp_status(f"login expired or revoked (HTTP {e.code}); open http://127.0.0.1:{cfg['port']}/spotify to log in again")
                return None
        # /me/player (not /currently-playing) also tells us which device is playing
        req = urllib.request.Request("https://api.spotify.com/v1/me/player?additional_types=episode",
                                     headers={"Authorization": "Bearer " + _sp["access"]})
        with urllib.request.urlopen(req, timeout=8) as r:
            if r.status == 204:
                sp_status("connected, but Spotify reports nothing playing on any device")
                return None
            j = json.loads(r.read() or b"null")
        item = j and j.get("item")
        device = (j or {}).get("device") or {}
        where = f"{device.get('name', '?')} ({device.get('type', '?')})"
        if not item:
            sp_status(f"connected; {where} is active but Spotify gives no track info "
                      f"(type: {(j or {}).get('currently_playing_type')}, e.g. an ad or private session)")
            return None
        if item.get("type") == "episode":
            artist, images = item.get("show", {}).get("name", ""), item.get("images") or item.get("show", {}).get("images", [])
        else:
            artist, images = ", ".join(a["name"] for a in item.get("artists", [])), item.get("album", {}).get("images", [])
        playing = bool(j.get("is_playing"))
        sp_status(f"{'playing' if playing else 'paused'} \"{item.get('name', '')}\" on {where}")
        return {"title": item.get("name", ""), "artist": artist,
                "art": images[0]["url"] if images else "", "playing": playing,
                "progress": j.get("progress_ms") or 0, "duration": item.get("duration_ms") or 0}
    except urllib.error.HTTPError as e:
        if e.code == 401:
            _sp["exp"] = 0
        raw = b""
        try:
            raw = e.read()
            detail = json.loads(raw).get("error", {}).get("message", "")
        except Exception:
            detail = raw.decode("utf-8", "replace").strip()[:160]
        hint = (" (Spotify now requires Premium for developer apps, and the account must be added under"
                " User Management; or set up Last.fm instead, see README)") if e.code == 403 else ""
        sp_status(f"API error HTTP {e.code} {detail}".strip() + hint)
        return None
    except Exception as e:
        sp_status(f"error: {e}")
        return None


# ---------------------------------------------------------------- nature clips
PEXELS_QUERIES = {
    "clear-day": ["sunny meadow", "sunlight forest", "calm lake sunny", "mountain valley sun"],
    "clear-night": ["starry night sky", "milky way timelapse", "moon night lake"],
    "cloudy": ["clouds timelapse mountains", "cloudy sky landscape", "overcast coast waves"],
    "fog": ["foggy forest", "misty mountains", "fog lake morning"],
    "rain": ["rain on leaves", "rain forest", "rain window nature", "rain lake"],
    "snow": ["snowfall forest", "snowy mountains", "snow falling trees"],
    "storm": ["thunderstorm lightning", "storm clouds timelapse", "stormy sea"],
    # seasons: bright, colorful picks
    "spring": ["cherry blossom", "tulip field colorful", "spring flowers butterflies", "blooming garden sunlight"],
    "spring-night": ["cherry blossom night lights", "spring night lanterns", "night garden lights"],
    "summer": ["tropical beach turquoise", "sunflower field", "summer ocean waves sunny", "colorful sunset beach"],
    "summer-night": ["summer night fireflies", "beach bonfire night", "starry sky summer"],
    "autumn": ["colorful autumn foliage", "fall leaves sunlight", "apple orchard autumn", "autumn lake reflection"],
    "autumn-night": ["autumn candles cozy", "harvest moon", "cozy fireplace autumn"],
    "winter": ["cozy cabin snow", "snowy forest sunrise", "winter fireplace cozy", "snowy mountains blue sky"],
    "winter-night": ["cozy fireplace", "snowy cabin night lights", "northern lights"],
    # holidays
    "newyear": ["new year fireworks", "fireworks night colorful", "sparklers celebration", "champagne celebration bokeh"],
    "valentine": ["red roses", "pink hearts bokeh", "pink tulips", "valentine candles"],
    "july4": ["fireworks night", "colorful fireworks", "summer fireworks", "sparklers night"],
    "halloween": ["halloween pumpkins", "jack o lantern", "halloween candles", "pumpkin patch"],
    "thanksgiving": ["pumpkins autumn cozy", "harvest pumpkins", "cozy fireplace autumn", "autumn candles table"],
    "christmas": ["christmas tree lights", "christmas lights bokeh", "snowy christmas village", "christmas fireplace cozy",
                  "christmas ornaments"],
}
FALLBACK_DIR = {"clear-day": "clear", "clear-night": "clear", "spring-night": "spring",
                "summer-night": "summer", "autumn-night": "autumn", "winter-night": "winter"}

# holiday windows (US calendar): (theme, start (month, day), end (month, day)), checked in order
HOLIDAYS = [
    ("newyear", (12, 31), (1, 2)),
    ("valentine", (2, 7), (2, 14)),
    ("july4", (7, 1), (7, 4)),
    ("halloween", (10, 15), (10, 31)),
    # thanksgiving and christmas depend on the 4th Thursday of November; see holiday()
]


def thanksgiving_day(year):
    import datetime
    nov1 = datetime.date(year, 11, 1)
    first_thu = 1 + (3 - nov1.weekday()) % 7
    return datetime.date(year, 11, first_thu + 21)


def holiday(today=None):
    import datetime
    d = today or datetime.date.today()
    md = (d.month, d.day)
    for name, start, end in HOLIDAYS:
        if (start <= md <= end) if start <= end else (md >= start or md <= end):
            return name
    tg = thanksgiving_day(d.year)
    if datetime.date(d.year, 11, 1) <= d <= tg:
        return "thanksgiving"
    if tg < d <= datetime.date(d.year, 12, 30):
        return "christmas"
    return None


def season(lat, month=None):
    m = month or time.localtime().tm_mon
    if lat is not None and lat < 0:          # southern hemisphere: seasons flip
        m = (m + 5) % 12 + 1
    return {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
            6: "summer", 7: "summer", 8: "summer"}.get(m, "autumn")


def get_background(weather):
    """Background set: holiday theme (default), plain season, or weather."""
    if os.environ.get("DEMO_BG"):
        return os.environ["DEMO_BG"]
    mode = cfg.get("background_mode", "holiday")
    if mode == "weather":
        return weather["scene"] if weather else "clear-day"
    if mode != "season":
        h = holiday()
        if h:
            return h
    is_day = weather["is_day"] if weather and "is_day" in weather else 6 <= time.localtime().tm_hour < 18
    lat = _loc[0] if _loc else None
    return season(lat) + ("" if is_day else "-night")


_pexels_cache = {}


def local_clip(scene):
    for name in (scene, FALLBACK_DIR.get(scene), "any"):
        if not name:
            continue
        d = CLIPS_DIR / name
        if d.is_dir():
            files = [f for f in d.iterdir() if f.suffix.lower() in (".mp4", ".webm", ".mov")]
            if files:
                f = random.choice(files)
                return {"url": f"/clips/{name}/{urllib.parse.quote(f.name)}", "credit": ""}
    return None


def pexels_clip(scene):
    key = cfg.get("pexels_api_key")
    if not key:
        return None
    hit = _pexels_cache.get(scene)
    if not hit or time.time() - hit[0] > 6 * 3600:
        found = []
        for q in PEXELS_QUERIES.get(scene, ["nature"]):
            try:
                _, j = http_json("https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
                    {"query": q, "orientation": "landscape", "size": "medium", "per_page": 10}),
                    headers={"Authorization": key})
            except Exception as e:
                print(f"  Pexels search failed: {e}")
                continue
            for v in j.get("videos", []):
                files = [f for f in v.get("video_files", [])
                         if f.get("file_type") == "video/mp4" and 1280 <= (f.get("width") or 0) <= 1920]
                if files:
                    best = max(files, key=lambda f: f["width"])
                    found.append({"url": best["link"],
                                  "credit": f"Video: {v.get('user', {}).get('name', 'Pexels')} / Pexels"})
        hit = _pexels_cache[scene] = (time.time(), found)
    return random.choice(hit[1]) if hit[1] else None


def get_clip(scene):
    return local_clip(scene) or pexels_clip(scene) or {"url": None}


# ---------------------------------------------------------------- wallpapers
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".jfif", ".webp", ".avif", ".gif", ".bmp")
_wall = {"last": None}


def wallpaper_dir():
    d = os.path.expandvars(os.path.expanduser(cfg.get("wallpaper_dir") or ""))
    return Path(d) if d else None


def wallpapers(report=False):
    """Image files to use as the background (subfolders included), honoring wallpaper_files."""
    d = wallpaper_dir()
    if not d:
        return []
    if not d.is_dir():
        if report:
            print(f"Wallpapers: folder not found: {d}")
        return []
    files = sorted((f for f in d.rglob("*") if f.is_file()), key=lambda f: str(f).lower())
    every = [f for f in files if f.suffix.lower() in IMAGE_EXT]
    wanted = cfg.get("wallpaper_files") or []
    if wanted:
        by_name = {f.name.lower(): f for f in every}
        picked = [by_name[w.lower()] for w in wanted if w.lower() in by_name]
        if report:
            print(f"Wallpapers: wallpaper_files limits the list to {wanted}; set it to [] to use every image")
            missing = [w for w in wanted if w.lower() not in by_name]
            if missing:
                print(f"  not found in {d}: {', '.join(missing)}")
        chosen = picked
    else:
        chosen = every
    if report:
        rel = lambda f: str(f.relative_to(d))
        print(f"Wallpapers: using {len(chosen)} of {len(every)} image(s) in {d}")
        for f in chosen[:30]:
            print(f"  - {rel(f)}")
        if len(chosen) > 30:
            print(f"  ... and {len(chosen) - 30} more")
        skipped = [f for f in files if f.suffix.lower() not in IMAGE_EXT and f.name.lower() != "desktop.ini"]
        if skipped:
            print(f"  skipped (not a supported image type): {', '.join(rel(f) for f in skipped[:10])}"
                  + (" ..." if len(skipped) > 10 else ""))
            if any(f.suffix.lower() in (".heic", ".heif") for f in skipped):
                print("  .heic photos can't be shown by the TV browser; save them as .jpg first")
    return chosen


def next_wallpaper():
    files = wallpapers()
    if not files:
        return {"url": None}
    choices = [f for f in files if str(f) != _wall["last"]] or files
    f = random.choice(choices)
    _wall["last"] = str(f)
    rel = f.relative_to(wallpaper_dir()).as_posix()
    print(f"  Wallpaper now: {rel}  ({len(files)} in rotation, next in {cfg.get('wallpaper_minutes', 10)} min)")
    return {"url": "/wallpaper/" + urllib.parse.quote(rel), "minutes": cfg.get("wallpaper_minutes", 10)}


# ---------------------------------------------------------------- web server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)) or body is None:
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local_only(self):
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self.send(403, "Open this from the PC itself: http://127.0.0.1:%d/spotify" % cfg["port"], "text/plain")
            return False
        return True

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path in ("/", "/index.html"):
            return self.send(200, (HERE / "dashboard.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/api/state":
            w = get_weather()
            music = get_music()
            # when the card can't show, tell the TV why (except plain "nothing playing")
            last = _sp_status["last"] or ""
            lastfm_on = bool(cfg.get("lastfm_user") and cfg.get("lastfm_api_key"))
            note = None if music or DEMO or lastfm_on or not cfg.get("spotify_client_id") \
                or "nothing playing" in last else last
            return self.send(200, {"weather": w, "music": music, "music_note": note,
                                   "background": get_background(w)})
        if u.path == "/api/clip":
            return self.send(200, get_clip(q.get("scene", "clear-day")))
        if u.path == "/api/wallpaper":
            return self.send(200, next_wallpaper())
        if u.path.startswith("/wallpaper/"):
            d = wallpaper_dir()
            name = urllib.parse.unquote(u.path[len("/wallpaper/"):])
            f = (d / name).resolve() if d else None
            if not f or d.resolve() not in f.parents or not f.is_file() or f.suffix.lower() not in IMAGE_EXT:
                return self.send(404, "not found", "text/plain")
            return self.send_file(f)
        if u.path.startswith("/clips/"):
            rel = urllib.parse.unquote(u.path[len("/clips/"):])
            f = (CLIPS_DIR / rel).resolve()
            if CLIPS_DIR.resolve() not in f.parents or not f.is_file():
                return self.send(404, "not found", "text/plain")
            return self.send_file(f)
        if u.path == "/spotify":
            if not self.local_only():
                return
            if not cfg.get("spotify_client_id"):
                return self.send(200, f"Put your Spotify Client ID in {CONFIG} (spotify_client_id), restart, then reload this page.",
                                 "text/plain; charset=utf-8")
            return self.send(302, "", "text/plain", {"Location": spotify_login_url()})
        if u.path == "/callback":
            if not self.local_only():
                return
            if q.get("state") != _sp["state"] or "code" not in q:
                return self.send(400, f"Spotify login failed: {q.get('error', 'state mismatch')}. Try /spotify again.", "text/plain")
            try:
                spotify_token({"grant_type": "authorization_code", "code": q["code"],
                               "redirect_uri": REDIRECT.format(port=cfg["port"]), "code_verifier": _sp["verifier"]})
            except Exception as e:
                return self.send(500, f"Token exchange failed: {e}", "text/plain")
            print("Spotify connected.")
            return self.send(200, "Spotify connected. You can close this tab.", "text/plain")
        self.send(404, "not found", "text/plain")

    def send_file(self, f):
        # minimal Range support so the TV's video player can seek/loop large files
        size = f.stat().st_size
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else max(0, size - int(b))
            end = int(b) if a and b else size - 1
        length = end - start + 1
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with f.open("rb") as fh:
            fh.seek(start)
            left = length
            try:
                while left > 0:
                    chunk = fh.read(min(1 << 16, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass


def serve():
    srv = ThreadingHTTPServer(("0.0.0.0", cfg["port"]), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---------------------------------------------------------------- TV watcher
class MemoryKeyStore:
    def __init__(self, key):
        self.key = key

    async def get_key(self, ip):
        return self.key

    async def set_key(self, ip, key):
        self.key = key


async def tv_connect(ip, key, unsigned):
    from bscpylgtv import WebOsClient
    from bscpylgtv.manifest import MANIFEST
    client = await WebOsClient.create(ip, ping_interval=None, states=[], client_key=key,
                                      storage=MemoryKeyStore(key), timeout_connect=4,
                                      connect_retry_attempts=1)
    if unsigned:
        client.manifest = {k: v for k, v in MANIFEST.items() if k not in ("signed", "signatures")}
    await asyncio.wait_for(client.connect(), 15)
    return client


async def send_input(client, ip, message):
    """Send a pointer/button event on the TV's input socket (counts as remote activity).
    Opened fresh each time so a dropped socket can't fail silently."""
    import ssl
    import websockets
    from bscpylgtv import endpoints as ep
    res = await client.request(ep.INPUT_SOCKET)
    path = res.get("socketPath")
    if not path:
        raise RuntimeError(f"TV gave no input socket: {res}")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    async with websockets.connect(path, ssl=ctx if path.startswith("wss") else None,
                                  ping_interval=None, open_timeout=5) as ws:
        await ws.send(message)
        await asyncio.sleep(0.2)


async def poke(client, ip):
    """Nudge the pointer 1px and back: resets LG's idle timer / dismisses its screen saver."""
    await send_input(client, ip, "type:move\ndx:1\ndy:0\ndown:0\n\n")
    await send_input(client, ip, "type:move\ndx:-1\ndy:0\ndown:0\n\n")


async def wake(client, ip):
    try:
        await poke(client, ip)
    except Exception as e:
        print(f"  could not send input to wake the TV: {e}")
    try:
        await client.turn_screen_on()
    except Exception:
        pass   # not every model/permission allows this; the pointer nudge is the main fix


async def watch_tv(url, launch_now):
    saved = json.loads(TV_KEY.read_text())
    ip, key, unsigned = saved["ip"], saved["client_key"], saved.get("unsigned", False)
    idle_apps = set(cfg["idle_apps"])
    need = cfg["idle_minutes"] * 60
    client, idle_since, launched, last_app = None, None, False, object()
    ours, launched_at, last_poke, poke_failed = False, 0.0, 0.0, False
    keep = cfg.get("keep_awake_seconds", 60)

    while True:
        try:
            if client is None or not client.is_connected():
                client = await tv_connect(ip, key, unsigned)
                print(f"Connected to TV {ip}")
            power = (await client.get_power_state()).get("state", "Active")
            app = await client.get_current_app()
            if app != last_app:
                print(f"  TV foreground app: {app}  (power: {power})")
                last_app = app
            now = time.time()
            # this TV reports its screen saver as a power state; other models as an app
            screensaver = power == "Screen Saver" or (bool(app) and "screensaver" in app.lower())
            # is our page what's on screen? (grace period while the browser starts)
            if app == "com.webos.app.browser" and ours:
                page_open = True
            else:
                page_open = False
                if now - launched_at > 20:
                    ours = False
            if page_open:
                # our page is on screen: keep LG's screen saver from taking over
                if screensaver:
                    print("  LG screen saver came up over the ambient screen; waking it")
                    await wake(client, ip)
                    last_poke = now
                elif keep and now - last_poke >= keep:
                    try:
                        await poke(client, ip)
                        if poke_failed:
                            print("  keep-awake works again")
                        poke_failed = False
                    except Exception as e:
                        if not poke_failed:
                            print(f"  keep-awake nudge failed: {e}")
                        poke_failed = True
                    last_poke = now
                await asyncio.sleep(15)
                continue
            if screensaver and not launched:
                # LG's screen saver means the TV is idle: open our page on top of it right away
                print(f"  LG screen saver is on ({app}); opening ambient screen over it: {url}")
                await client.launch_app_with_params("com.webos.app.browser", {"target": url})
                launched, launch_now, ours, launched_at, last_poke = True, False, True, time.time(), 0.0
                await asyncio.sleep(3)
                await wake(client, ip)
            if not screensaver and (power != "Active" or app not in idle_apps):
                idle_since, launched = None, False
            else:
                idle_since = idle_since or now
                if launch_now or (not launched and now - idle_since >= need):
                    print(f"  Opening ambient screen on TV: {url}")
                    await client.launch_app_with_params("com.webos.app.browser", {"target": url})
                    launched, launch_now, ours, launched_at, last_poke = True, False, True, time.time(), 0.0
            if launch_now and app not in idle_apps:   # --now while something else is on: open anyway
                print(f"  Opening ambient screen on TV: {url}")
                await client.launch_app_with_params("com.webos.app.browser", {"target": url})
                launched, launch_now, ours, launched_at, last_poke = True, False, True, time.time(), 0.0
                await asyncio.sleep(3)
                await wake(client, ip)
        except Exception as e:
            if client is not None:
                print(f"  TV not reachable ({type(e).__name__}); retrying in 30s")
                try:
                    await client.disconnect()
                except Exception:
                    pass
            client = None
            await asyncio.sleep(30)
            continue
        await asyncio.sleep(15)


def main():
    serve()
    port = cfg["port"]
    url = f"http://{lan_ip()}:{port}/"
    print(f"Ambient page: {url}   (preview on this PC: http://127.0.0.1:{port}/)")
    if not cfg.get("spotify_client_id"):
        print(f"Spotify: not set up. Add spotify_client_id to {CONFIG}, restart, then open http://127.0.0.1:{port}/spotify")
    elif not cfg.get("spotify_refresh_token"):
        print(f"Spotify: log in once at http://127.0.0.1:{port}/spotify")
    wallpapers(report=True)
    if not cfg.get("pexels_api_key") and not CLIPS_DIR.exists():
        print("Nature clips: none set up yet, so drawn holiday/season scenes are shown (see README).")
    if DEMO:
        print("Demo mode: sample data, TV not contacted. Ctrl+C to stop.")
        while True:
            time.sleep(3600)
    if not TV_KEY.exists():
        sys.exit(f"No TV key at {TV_KEY}. Run lgtv_setup.py first.")
    print(f"Watching the TV: the ambient screen opens after {cfg['idle_minutes']} min on the home screen, "
          "or as soon as LG's screen saver starts. Ctrl+C to stop.")
    asyncio.run(watch_tv(url, "--now" in sys.argv))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
