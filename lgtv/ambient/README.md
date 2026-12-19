# LG TV ambient screen

When the TV sits idle on the home screen for a minute, or LG's own screen saver
starts, your PC opens a full-screen page on it with:

- the time and date
- local weather (location detected from your internet connection; Open-Meteo, no key)
- the Spotify track that is playing on your account, with album art and progress
- a colorful background clip for the time of year: holiday themes (New Year,
  Valentine's, July 4th, Halloween, Thanksgiving, Christmas) and bright seasonal
  scenes in between, or a drawn animated scene when no clip is available

LG does not let apps replace its real screen saver without rooting the TV, so
this runs as a page in the TV's web browser. Your PC has to be on and running
`ambient.py`. Press **Home** on the remote to leave it. It reopens after the TV
has been idle on the home screen again.

## 1. Get the files (Windows)

```
mkdir %USERPROFILE%\lgtv-ambient
cd %USERPROFILE%\lgtv-ambient
curl -L -o ambient.py     https://raw.githubusercontent.com/90insu/90insu/claude/wizardly-allen-fm3869/lgtv/ambient/ambient.py
curl -L -o dashboard.html https://raw.githubusercontent.com/90insu/90insu/claude/wizardly-allen-fm3869/lgtv/ambient/dashboard.html
curl -L -o start_ambient.bat https://raw.githubusercontent.com/90insu/90insu/claude/wizardly-allen-fm3869/lgtv/ambient/start_ambient.bat
```

`lgtv_setup.py` must have paired once already, because it saves the key in
`%USERPROFILE%\.lgtv_client_key.json`.

## 2. Preview on the PC

```
python3 ambient.py --demo
```

Open http://127.0.0.1:8765/ in your PC browser to see the page with sample
data. Press Ctrl+C to stop.

## 3. Run it for real

```
python3 ambient.py --now
```

`--now` opens the page on the TV immediately so you can check it. Without
`--now`, it waits for `idle_minutes` (default 1) on the home screen, or opens as
soon as LG's screen saver starts. LG's screen saver begins after about 2
minutes, so keep `idle_minutes` below 2.

When Windows Firewall asks about Python, allow it on **private networks**.
Otherwise the TV cannot load the page.

## 4. Spotify (one time)

1. Go to https://developer.spotify.com/dashboard, log in, and click **Create app**.
2. Enter any name and description. Under **Redirect URIs**, add exactly
   `http://127.0.0.1:8765/callback`. Under APIs, tick **Web API**. Save.
3. Open the app's **Settings** and copy the **Client ID**.
4. Open `%USERPROFILE%\.lgtv_ambient.json` and paste it into `"spotify_client_id"`.
5. Restart `ambient.py`, then open http://127.0.0.1:8765/spotify **on the PC**
   and approve.

The login is remembered. No client secret is needed: the login uses PKCE, a
method that works without one.

## 4b. Music without Spotify Premium: Last.fm

Since February 2026 Spotify only allows developer apps whose owner has
Premium, and only for accounts added under the app's **User Management**.
Otherwise the TV shows `Spotify: API error HTTP 403`. Last.fm works with
Spotify Free:

1. Create a free account at https://www.last.fm.
2. In Last.fm **Settings → Applications**, connect **Spotify** (scrobbling).
   What you play on Spotify, on any device including the TV, now shows on
   Last.fm.
3. Get an API key at https://www.last.fm/api/account/create (any app name).
4. In `%USERPROFILE%\.lgtv_ambient.json`, set `"lastfm_user"` to your Last.fm
   user name and `"lastfm_api_key"` to the key. Restart `ambient.py`.

The card then shows the track, artist and album art (no progress bar, since
Last.fm doesn't report it). If Spotify works, it is used first.

## 5a. Your own wallpapers

Images in a folder on your PC take priority over clips and drawn scenes. They
fill the screen with a slow zoom and crossfade to another image every
`wallpaper_minutes`.

```
"wallpaper_dir": "C:\\Users\\<you>\\OneDrive\\바탕 화면\\TV_Wallpapers",
"wallpaper_files": ["Lea_3.png"],
```

- `wallpaper_files` lists the file names to use. Leave it empty (`[]`) to use
  every image in the folder (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.bmp`).
- On first start the program fills in the OneDrive `바탕 화면\TV_Wallpapers`
  folder for you and uses every image in it.
- The console prints which images it found, or which names are missing.
- To go back to clips and drawn scenes, set `"wallpaper_dir": ""`.

## 5. Background clips (pick one or both)

The background follows the calendar (US holidays):

| dates | theme |
|---|---|
| Dec 31 – Jan 2 | `newyear` (fireworks) |
| Feb 7 – 14 | `valentine` (roses, hearts) |
| Jul 1 – 4 | `july4` (fireworks) |
| Oct 15 – 31 | `halloween` (pumpkins, jack-o'-lanterns) |
| Nov 1 – Thanksgiving | `thanksgiving` (pumpkins, cozy fireplace) |
| day after Thanksgiving – Dec 30 | `christmas` (tree lights, snowy village) |
| any other day | `spring` / `summer` / `autumn` / `winter`, with `-night` versions after dark |

Set `"background_mode"` to `"season"` to skip the holidays, or to `"weather"`
for weather-matched clips.

- **Your own videos:** create a folder next to `ambient.py` named after the
  theme, such as `clips\christmas`, `clips\thanksgiving`, `clips\winter` or
  `clips\winter-night`, plus `clips\any` as a catch-all. Drop `.mp4` files in
  them; 1080p H.264 plays best on the TV. When a night folder is empty, the day
  folder is used.
- **Automatic from Pexels (free):** get an API key at https://www.pexels.com/api/
  and put it in `"pexels_api_key"`. The script searches for clips such as
  "christmas tree lights", "harvest pumpkins" or "tulip field colorful", and
  shows a credit line as Pexels asks.

Your own folders win when both are set up. With neither, it shows drawn
animated scenes: Christmas lights, fireworks, hearts, a Halloween moon, glowing
harvest leaves, petals and snow.

## Settings (`%USERPROFILE%\.lgtv_ambient.json`)

| key | default | meaning |
|---|---|---|
| `keep_awake_seconds` | 60 | while the ambient screen shows, nudge the TV's pointer 1px this often so LG's screen saver never takes over (0 = off) |
| `idle_minutes` | 1 | minutes on the home screen before the page opens (keep under 2) |
| `units` | `fahrenheit` | or `celsius` |
| `wallpaper_dir` | your OneDrive `바탕 화면\TV_Wallpapers` | folder of your own images (empty = off) |
| `wallpaper_files` | `[]` | file names to use; `[]` = every image in the folder |
| `wallpaper_minutes` | 10 | minutes between images |
| `lastfm_user`, `lastfm_api_key` | `""` | Last.fm fallback for the music card |
| `background_mode` | `holiday` | `holiday`, `season` or `weather` |
| `location_override` | `""` | `"37.56,-122.32"` if the IP location is wrong |
| `idle_apps` | home, launcher, screensaver | TV apps that count as idle; the console prints the app name the TV reports |
| `port` | 8765 | change if something else uses it (and update the Spotify redirect URI) |

## Start automatically with Windows

Press Win+R, type `shell:startup`, and put a shortcut to `start_ambient.bat`
in that folder.
