# GitHub MCP Stack: repos, status and setup commands

Every repo below was checked on 2026-12-17 (it resolves on GitHub and its README was read). Package versions are from PyPI/npm on the same day.

## 1. Stack

| Module (spec section 4) | Repo / package | Status | Role here |
|---|---|---|---|
| Research: web fetch | [modelcontextprotocol/servers](https://github.com/modelcontextprotocol/servers) `src/fetch`, PyPI `mcp-server-fetch` 2026.12.11 | Exists, MIT | Read articles, RSS, official pages |
| Research: free search | [nickclyde/duckduckgo-mcp-server](https://github.com/nickclyde/duckduckgo-mcp-server), PyPI `duckduckgo-mcp-server` 0.7.0 | Exists, keyless | Default free search |
| Research: search (optional) | [brave/brave-search-mcp-server](https://github.com/brave/brave-search-mcp-server), npm `@brave/brave-search-mcp-server` 2.2.0 | Exists, needs `BRAVE_API_KEY` | Optional |
| Research: Reddit | [Hawstein/mcp-server-reddit](https://github.com/Hawstein/mcp-server-reddit), PyPI `mcp-server-reddit` | Exists | Hot questions in finance subs |
| Research: YouTube | [jkawamoto/mcp-youtube-transcript](https://github.com/jkawamoto/mcp-youtube-transcript) | Exists, MIT | Hook/retention study (never re-uploaded) |
| HTML to image | [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp), npm `@playwright/mcp` 0.0.87 | Exists | Optional HTML card renders; the pipeline uses Pillow (faster, no browser) |
| Video/audio (FFmpeg MCP) | [misbahsy/video-audio-mcp](https://github.com/misbahsy/video-audio-mcp) | Exists, MIT | Interactive edits; the pipeline calls FFmpeg directly |
| Kokoro TTS MCP | [mberg/kokoro-tts-mcp](https://github.com/mberg/kokoro-tts-mcp) + model [hexgrad/kokoro](https://github.com/hexgrad/kokoro) (PyPI `kokoro` 0.9.4, Python <3.13) | Exists | Alternative local voice |
| Edge-TTS | [rany2/edge-tts](https://github.com/rany2/edge-tts), PyPI `edge-tts` 7.4.2 | Exists | Default narration (word timings for kinetic captions) |
| Kokoro server (optional) | [remsky/Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) | Exists | Self-hosted Kokoro API if you want it |
| Video gen (spec example) | [the-code-learner/MCP-video-gen](https://github.com/the-code-learner/MCP-video-gen) | **Exists, but not free-cloud.** Portainer/Docker stack that drives a self-hosted ComfyUI/Blender (needs your own GPU host) | Not used by default |
| Video gen (spec example) | [Comfy-Org/comfy-mcp](https://github.com/Comfy-Org/comfy-mcp) | **Exists, but needs a self-hosted ComfyUI** (AGPL-3.0 or commercial). Hosted variant `https://cloud.comfy.org/mcp` runs on Comfy Cloud GPUs and needs an account | Not used by default |
| Publishing | Buffer official remote MCP `https://mcp.buffer.com/mcp` (OAuth) + GraphQL API `https://api.buffer.com` | Official | Queue, drafts, metrics |
| LLM | Groq (`openai/gpt-oss-120b`, `llama-3.3-70b-versatile`), Gemini API free tier | Free tiers | Script/JSON generation |

**Flags.** All repos named in your spec exist. Two do not meet the "free cloud" requirement as written: both video-generation MCPs need a GPU ComfyUI host. The zero-budget substitute is real stock footage from the free Pexels and Pixabay APIs (`alm/footage.py`), which also satisfies the "no distorted faces or hands" rule better than generated video. One other change from common advice: **GitHub Models' inference API was retired on 2026-07-30**, so the LLM chain uses Groq and Gemini free tiers instead.

## 2. Setup commands

### 2a. Cloud pipeline (required)

```bash
# 1. New private (or public) GitHub repo, then push this folder
git init act-like-money && cd act-like-money
cp -r /path/to/this/folder/. .
git add . && git commit -m "Act Like Money pipeline"
git branch -M main
git remote add origin https://github.com/<you>/act-like-money.git
git push -u origin main

# 2. Secrets and variables (GitHub CLI; or Settings > Secrets and variables > Actions)
gh secret set GROQ_API_KEY          # console.groq.com (free)
gh secret set GEMINI_API_KEY        # aistudio.google.com (free tier)
gh variable set GEMINI_MODEL --body "<a model id from aistudio.google.com/rate-limit>"
gh secret set PEXELS_API_KEY        # pexels.com/api (free)
gh secret set PIXABAY_API_KEY       # pixabay.com/api/docs (free)
gh secret set YOUTUBE_API_KEY       # optional: Google Cloud console, YouTube Data API v3
gh secret set BUFFER_API_KEY        # developers.buffer.com > Get API Key
gh variable set BUFFER_ORG_ID --body "<org id>"
gh variable set BUFFER_CHANNEL_ID --body "<Facebook Page channel id>"
gh secret set ALERT_WEBHOOK_URL     # optional: Discord/Slack/ntfy incoming webhook for the Quality Gate

# 3. First test run (renders only, nothing sent to Buffer)
gh workflow run act-like-money-daily -f dry_run=true
```

To find the org and channel IDs, ask Claude with the Buffer connector ("list my Buffer channels"), or call `get_account` then `list_channels` on the Buffer MCP.

### 2b. Local smoke test (no keys needed)

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
sudo apt-get install -y ffmpeg            # macOS: brew install ffmpeg
python -m pytest -q tests/
python run_daily.py --offline --stub --dry-run --out out   # sample payloads, test footage, tone audio
```

### 2c. Interactive MCP servers (Claude Code)

```bash
# prerequisites: uv (https://docs.astral.sh/uv), Node 18+, ffmpeg
claude mcp add fetch -- uvx mcp-server-fetch
claude mcp add ddg-search -- uvx duckduckgo-mcp-server
claude mcp add reddit -- uvx mcp-server-reddit
claude mcp add youtube-transcript -- uvx --from git+https://github.com/jkawamoto/mcp-youtube-transcript mcp-youtube-transcript
claude mcp add playwright -- npx @playwright/mcp@latest --headless
claude mcp add --transport http buffer https://mcp.buffer.com/mcp

git clone https://github.com/misbahsy/video-audio-mcp && (cd video-audio-mcp && uv sync)
claude mcp add video-audio -- uv --directory "$PWD/video-audio-mcp" run server.py

git clone https://github.com/mberg/kokoro-tts-mcp && cd kokoro-tts-mcp
curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
cd .. && claude mcp add kokoro-tts -e TTS_VOICE=af_heart -e TTS_SPEED=1.0 -e S3_ENABLED=false -- uv --directory "$PWD/kokoro-tts-mcp" run mcp-tts.py
```

Claude Desktop / Cursor users: copy `mcp/mcp.json` into the client's config and replace `/ABS/PATH`.

## 3. Buffer API facts this code relies on (developers.buffer.com, Dec 2026)

- Endpoint `https://api.buffer.com`, header `Authorization: Bearer <key>`.
- Media: single-request tus `POST https://uploads.buffer.com/uploads` (headers `Tus-Resumable: 1.0.0`, `Upload-Length`, `Upload-Metadata: filename <b64>,organizationId <b64>`), up to 100 MB, returns the asset with `id`. URL import: `POST /uploads/url` with `{url, metadata:{name, organizationId}}`.
- `createPost` input: `channelId, text, schedulingType, mode (addToQueue|shareNow|shareNext|customScheduled), dueAt, saveToDraft, assets[{image|video:{id}}], metadata.facebook{type: post|reel|story, firstComment}`.
- The Facebook metadata has no AI-label field. `firstComment` is a paid-plan feature.
- Metrics: `posts(first, input:{organizationId, filter:{status, channelIds}})` returns `metrics{type name value unit}`. The input type name `PostsInput` in `buffer_client.py` is my best reading of the reference; if Buffer rejects it, the analytics step logs the error and publishing carries on.
