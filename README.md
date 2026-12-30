<a href="https://downstream-ten.vercel.app"><img src="docs/readme/banner.svg" alt="DOWNSTREAM: videos from TikTok, Facebook and Instagram flow into one stream and save as MP4, MP3 or M4A" width="100%"></a>

<h1 align="center">DOWNSTREAM: All-In-One Video Downloader</h1>

<p align="center">
  Download videos and audio from <b>TikTok, Facebook and Instagram Reels</b>.<br>
  Free, no account, and it runs entirely on Vercel.
</p>

<p align="center">
  <a href="https://downstream-ten.vercel.app"><img src="https://img.shields.io/badge/Open_the_live_site-6DABC4?style=for-the-badge&logo=vercel&logoColor=10262B" alt="Open the live site"></a>
  <a href="https://vercel.com/new/clone?repository-url=https://github.com/joshuaarao42-arch/DOWNSTREAM"><img src="https://img.shields.io/badge/Deploy_your_own-1F2D2E?style=for-the-badge&logo=vercel&logoColor=F5EFEA" alt="Deploy your own on Vercel"></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/FastAPI-658689?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/TypeScript-658689?logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/yt--dlp-658689" alt="yt-dlp">
  <img src="https://img.shields.io/badge/ffmpeg-658689?logo=ffmpeg&logoColor=white" alt="ffmpeg">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-658689" alt="MIT license"></a>
</p>

## See it in action

<p align="center">
  <img src="docs/readme/demo.gif" alt="Pasting a TikTok link, choosing 720p and watching the download progress until the file is saved" width="860">
</p>

<p align="center"><sub>The real interface, recorded with sample data.</sub></p>

1. **Copy the link** from any public TikTok, Facebook video or Instagram Reel.
2. **Paste it and press Fetch.** The platform is detected and the title, thumbnail and qualities load.
3. **Pick a format.** The file saves straight to your device.

| | Formats |
|---|---|
| 🎬 **Video** | 1080p, 720p, 480p or Best, as MP4 |
| 🎵 **Audio** | MP3 at 192 kbps or high quality M4A |

## How it works on Vercel

<img src="docs/readme/flow.svg" alt="One POST request goes to the Vercel Function, and one streamed response carries progress lines, a file header and the raw bytes back to the browser" width="100%">

Vercel Functions don't keep memory or files between requests, so a download happens in
**one streamed request**:

1. `POST /api/download {url, format}` starts the job.
2. The response streams JSON progress lines (connecting, downloading %, merging) and keep-alive pings.
3. When the file is ready, a `{"type":"file","filename":…,"size":…}` line is sent, followed by the raw bytes.
4. The browser shows progress the whole way, then saves the file with the right name.
5. The scratch folder in `/tmp` is deleted as soon as the request ends.

The API is a FastAPI function (yt-dlp + ffmpeg) under `/api`. The static TypeScript frontend is served from Vercel's CDN.

### API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/inspect` `{url}` | Title, thumbnail, uploader, duration, platform, available formats |
| POST | `/api/download` `{url, format}` | Streamed progress + file. `format`: `1080p` `720p` `480p` `best` `mp3` `m4a` |
| GET | `/api/health` | yt-dlp version, ffmpeg present, cookies configured |
| GET | `/api/docs` | Interactive API docs |

## Deploy to Vercel

The quickest way is the **Deploy your own** button at the top. To do it by hand:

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
   `"status":"ok"` and `"ffmpeg":true`. Then open the site itself.

Or from a terminal: `npm i -g vercel && vercel --prod` inside the folder.

## Run locally

Needs Python 3.11+. ffmpeg installs through pip.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
# open http://localhost:8000
```

Editing the frontend? Change the files in `web/`, then run `cd web && npm install && npm run build`.
That writes the minified site into `public/`; commit both folders. Vercel serves `public/` as is.

Tests: `pip install -r requirements-dev.txt && pytest -q`

<details>
<summary><b>Project structure</b></summary>
<br>

```
downstream/
├── app/                 FastAPI app (Vercel detects app/main.py)
│   ├── main.py          routes: /api/health, /api/inspect, /api/download
│   ├── downloader.py    yt-dlp inspect + streaming download, ffmpeg discovery
│   ├── security.py      SSRF allowlist, short-link resolver, rate limiter
│   ├── models.py        Pydantic models
│   └── config.py        environment settings
├── public/              minified site served by Vercel's CDN (generated, committed)
├── web/                 readable frontend source: index.html, styles.css, src/app.ts
│   └── build.mjs        builds and minifies web/ → public/
├── tests/               pytest suite (runs offline)
├── requirements.txt     Python deps; ffmpeg comes from pip, no system installs
└── vercel.json          function duration, headers
```

</details>

## Configuration

<details>
<summary><b>Settings (all optional)</b></summary>
<br>

Set in **Vercel → Project → Settings → Environment Variables**, then redeploy.

| Variable | Default | Meaning |
|---|---|---|
| `YTDLP_COOKIES_B64` | (empty) | Base64 of a `cookies.txt` file (see below) |
| `YTDLP_PROXY` | (empty) | Outbound proxy for yt-dlp, e.g. `socks5://user:pass@host:1080` |
| `RATE_INSPECT` / `RATE_DOWNLOAD` | 20 / 8 | Requests per minute per IP (per instance) |
| `TRUST_PROXY` | `true` | Read the visitor's IP from `X-Forwarded-For` (last entry). Set to `false` if the app is reachable without a proxy in front |
| `ALLOWED_ORIGINS` | `*` | CORS; only matters if another site calls this API |
| `MAX_FILESIZE_MB`, `DOWNLOAD_TIMEOUT`, `MAX_DURATION_SECONDS`, `MAX_CONCURRENT_DOWNLOADS` | see Limits below | Limits |

</details>

<details>
<summary><b>Limits on Vercel (and how to raise them)</b></summary>
<br>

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

</details>

## Troubleshooting

- **Instagram or Facebook keeps failing ("login required", rate limits).**
  These platforms often limit cloud servers (Vercel runs on AWS). Give yt-dlp browser cookies:
  1. In a browser where you're logged in, export cookies for instagram.com / facebook.com
     with an extension like "Get cookies.txt LOCALLY" (use a spare account).
  2. Base64 it: `base64 -w0 cookies.txt` (macOS: `base64 -i cookies.txt`; Windows PowerShell:
     `[Convert]::ToBase64String([IO.File]::ReadAllBytes("cookies.txt"))`).
  3. Paste the result into `YTDLP_COOKIES_B64` on Vercel and redeploy. `/api/health` will show `"cookies":true`.
- **A platform suddenly breaks.** Redeploy (with build cache cleared) to pull the newest yt-dlp.
- **Download fails near the end of long videos.** It hit the 300 s limit. Use a lower quality,
  or raise the limits on Vercel Pro (see Configuration).

---

<p align="center"><img src="web/assets/logo.svg" alt="" width="44"></p>

<p align="center">
  For personal use only. Please respect copyright and platform terms of service.<br>
  Not affiliated with TikTok, Facebook or Instagram. Released under the <a href="LICENSE">MIT License</a>.
</p>
