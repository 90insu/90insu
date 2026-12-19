# LG TV ambient screen

When the TV sits on the home screen for a few minutes, your PC opens a
full-screen page on it with:

- the time and date
- local weather (location detected from your internet connection; Open-Meteo, no key)
- the Spotify track that is playing on your account, with album art and progress
- a nature clip for the current season (spring, summer, autumn, winter), with
  night versions after dark, or a drawn animated scene when no clip is available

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
`--now`, it waits for `idle_minutes` (default 5) on the home screen.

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

## 5. Nature clips (pick one or both)

Backgrounds follow the season (flipped automatically south of the equator),
with a night version after dark. To go back to weather-based clips, set
`"background_mode": "weather"`.

- **Your own videos:** create folders next to `ambient.py` named
  `clips\spring`, `clips\summer`, `clips\autumn`, `clips\winter`. Optionally
  add night versions (`clips\winter-night` and so on) and `clips\any` as a
  catch-all. Drop `.mp4` files in them; 1080p H.264 plays best on the TV. When
  a night folder is empty, the day folder is used.
- **Automatic from Pexels (free):** get an API key at https://www.pexels.com/api/
  and put it in `"pexels_api_key"`. The script searches for clips such as
  "cherry blossom", "autumn leaves forest" or "winter night snow", and shows a
  credit line as Pexels asks.

Your own folders win when both are set up. With neither, it shows drawn
animated scenes.

## Settings (`%USERPROFILE%\.lgtv_ambient.json`)

| key | default | meaning |
|---|---|---|
| `idle_minutes` | 5 | minutes on the home screen before the page opens |
| `units` | `fahrenheit` | or `celsius` |
| `background_mode` | `season` | `season` or `weather` |
| `location_override` | `""` | `"37.56,-122.32"` if the IP location is wrong |
| `idle_apps` | home, launcher, screensaver | TV apps that count as idle; the console prints the app name the TV reports |
| `port` | 8765 | change if something else uses it (and update the Spotify redirect URI) |

## Start automatically with Windows

Press Win+R, type `shell:startup`, and put a shortcut to `start_ambient.bat`
in that folder.
