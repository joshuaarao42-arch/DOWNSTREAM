# DOWNSTREAM: All-In-One Video Downloader

Download videos and audio from **YouTube, TikTok, Facebook and Instagram Reels**.
Built to run entirely on **Vercel**: a FastAPI function (yt-dlp + ffmpeg) under `/api`
and a static TypeScript frontend served from Vercel's CDN.

```
downstream/
├── app/                 FastAPI app (Vercel detects app/main.py)
│   ├── main.py          routes: /api/health, /api/inspect, /api/download
│   ├── downloader.py    yt-dlp inspect + streaming download, ffmpeg/deno discovery
│   ├── security.py      SSRF allowlist, short-link resolver, rate limiter
│   ├── models.py        Pydantic models
│   └── config.py        environment settings
├── public/              static site served by Vercel's CDN
│   ├── index.html, styles.css, config.js, favicon.svg, assets/
│   └── dist/app.js      compiled frontend (committed; no Node build needed)
├── web/                 TypeScript source → public/dist (only for editing)
├── tests/               pytest suite (runs offline)
├── requirements.txt     Python deps; ffmpeg and Deno come from pip, no system installs
└── vercel.json          function duration, headers
```

## Deploy to Vercel

1. Push this folder to a GitHub repo:
   ```bash
   cd downstream
   git init && git add . && git commit -m "DOWNSTREAM"
   git branch -M main
   git remote add origin https://github.com/<you>/downstream.git
   git push -u origin main
   ```
2. On vercel.com: **Add New → Project → Import** the repo. Leave every setting as detected
   (Framework: FastAPI, Root Directory: `./`). Click **Deploy**.
3. Open `https://<your-project>.vercel.app/api/health`. You should see
   `"status":"ok"`, `"ffmpeg":true` and `"deno":true`. Then open the site itself.

Or from a terminal: `npm i -g vercel && vercel --prod` inside the folder.

## How it works on Vercel

Vercel Functions don't keep memory or files between requests, so a download happens in
**one streamed request**:

1. `POST /api/download {url, format}` starts the job.
2. The response streams JSON progress lines (connecting, downloading %, merging) and keep-alive pings.
3. When the file is ready, a `{"type":"file","filename":…,"size":…}` line is sent, followed by the raw bytes.
4. The browser shows progress the whole way, then saves the file with the right name.
5. The scratch folder in `/tmp` is deleted as soon as the request ends.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/inspect` `{url}` | Title, thumbnail, uploader, duration, platform, available formats |
| POST | `/api/download` `{url, format}` | Streamed progress + file. `format`: `1080p` `720p` `480p` `best` `mp3` `m4a` |
| GET | `/api/health` | yt-dlp version, ffmpeg/deno present, cookies configured |
| GET | `/api/docs` | Interactive API docs |

## Limits on Vercel (and how to raise them)

| Setting | Default on Vercel | Why |
|---|---|---|
| Whole request | 300 s | Vercel Hobby maximum (set in `vercel.json`) |
| `DOWNLOAD_TIMEOUT` | 200 s | Time to fetch + merge, leaving time to send the file |
| `MAX_FILESIZE_MB` | 400 | Keeps within the function's temporary disk space |
| `MAX_DURATION_SECONDS` | 5400 (90 min) | Rejects very long videos up front |
| `MAX_CONCURRENT_DOWNLOADS` | 2 per instance | Protects CPU during ffmpeg merges |

On **Vercel Pro** you can raise `maxDuration` in `vercel.json` to 800 and then raise
`DOWNLOAD_TIMEOUT` (e.g. 600) in **Project → Settings → Environment Variables**. Redeploy after changing them.

For long or 1080p videos on slow connections, 720p is the safer choice.

## Settings (all optional)

Set in **Vercel → Project → Settings → Environment Variables**, then redeploy.

| Variable | Default | Meaning |
|---|---|---|
| `YTDLP_COOKIES_B64` | (empty) | Base64 of a `cookies.txt` file (see below) |
| `DENO_VERSION` | 2.9.8 | Deno release downloaded at runtime for YouTube |
| `YTDLP_PROXY` | (empty) | Outbound proxy for yt-dlp, e.g. `socks5://user:pass@host:1080` |
| `RATE_INSPECT` / `RATE_DOWNLOAD` | 20 / 8 | Requests per minute per IP (per instance) |
| `ALLOWED_ORIGINS` | `*` | CORS; only matters if another site calls this API |
| `MAX_FILESIZE_MB`, `DOWNLOAD_TIMEOUT`, `MAX_DURATION_SECONDS`, `MAX_CONCURRENT_DOWNLOADS` | see above | Limits |

## Troubleshooting

- **YouTube says "Sign in to confirm you're not a bot", or Instagram keeps failing.**
  These platforms often block cloud servers (Vercel runs on AWS). Give yt-dlp browser cookies:
  1. In a browser where you're logged in, export cookies for youtube.com / instagram.com
     with an extension like "Get cookies.txt LOCALLY" (use a spare account).
  2. Base64 it: `base64 -w0 cookies.txt` (macOS: `base64 -i cookies.txt`; Windows PowerShell:
     `[Convert]::ToBase64String([IO.File]::ReadAllBytes("cookies.txt"))`).
  3. Paste the result into `YTDLP_COOKIES_B64` on Vercel and redeploy. `/api/health` will show `"cookies":true`.
- **`"deno":false` in /api/health.** Vercel's Python bundle drops pip-installed programs, so the
  server downloads the official Deno release (about 40 MB) into `/tmp` the first time an instance
  needs it. If this shows `false`, the download failed; check the function logs. Pin another
  version with the `DENO_VERSION` environment variable.
- **A platform suddenly breaks.** Redeploy (with build cache cleared) to pull the newest yt-dlp.
- **Download fails near the end of long videos.** It hit the 300 s limit. Use a lower quality,
  or raise the limits on Vercel Pro (see above).

## Run locally

Needs Python 3.10+. ffmpeg and Deno install through pip.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
# open http://localhost:8000
```

Editing the frontend? `cd web && npm install && npm run build` (writes `public/dist/app.js`).

Tests: `pip install -r requirements-dev.txt && pytest -q`

---
For personal use only. Please respect copyright and platform terms of service.
