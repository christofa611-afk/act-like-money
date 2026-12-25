# Act Like Money: autonomous pain-to-solution Facebook pipeline

Every day this pipeline produces and schedules three posts for the Facebook Page "Act Like Money": 1 Format A breakdown card (1080x1350 PNG) and 2 Reels (Format B lifestyle B-roll, Format C countdown, both 1080x1920). Every post pairs one real financial pain with one realistic fix. It runs on free tiers only, on a GitHub Actions runner, and keeps no local storage.

## Deliverable 1: architecture and MCP stack
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): system diagram (Mermaid), daily run, self-healing, honest automation score, free-tier capacity
- [docs/MCP_STACK.md](docs/MCP_STACK.md): each verified repo, flags, and exact setup commands
- [mcp/mcp.json](mcp/mcp.json): MCP client config
- [.github/workflows/daily.yml](.github/workflows/daily.yml): daily cloud run plus a heartbeat check

## Deliverable 2: master content and prompt engine
- [schema/content_payload.schema.json](schema/content_payload.schema.json): JSON Schema for every post
- [prompts/system_master.md](prompts/system_master.md) plus the [Format A](prompts/format_a_breakdown_card.md), [Format B](prompts/format_b_lifestyle_reel.md) and [Format C](prompts/format_c_countdown_reel.md) templates
- [alm/prompt_engine.py](alm/prompt_engine.py): fills the templates, calls the LLM, validates, retries, and falls back to the evergreen pool when needed
- [alm/affiliate_matcher.py](alm/affiliate_matcher.py) + [config/affiliates.json](config/affiliates.json): matches each post to one of the 6 Selar links, rotates them, and writes the pinned comment
- [alm/validator.py](alm/validator.py) + [docs/COMPLIANCE.md](docs/COMPLIANCE.md): Facebook safety gate (AI label, no bait, no links in the post, educational framing)
- [examples/](examples/): one validated sample payload per format, plus a rendered card

## Other pieces
`alm/render_card.py` (Format A), `alm/footage.py` (Pexels/Pixabay, 1080p+ floor, sharpness check), `alm/assemble_reel.py` (Edge-TTS, kinetic captions, -14 LUFS, music ducked -24 dB, temp files deleted), `alm/buffer_client.py` (official Buffer API), `alm/analytics.py` (self-optimisation loop), `alm/quality_gate.py` (daily human gate), `run_daily.py` (orchestrator).

## Quick start
```bash
pip install -r requirements.txt          # Python 3.12, plus ffmpeg on PATH
python -m pytest -q tests/               # 13 compliance/matcher tests
python run_daily.py --offline --stub --dry-run --out out   # full run with no keys
python -m alm.prompt_engine --format C --print-prompt      # see the exact prompt sent to the LLM
```
For the cloud setup (secrets, Buffer IDs, first dry run), see [docs/MCP_STACK.md](docs/MCP_STACK.md#2-setup-commands).

## What still needs you
With `META_PAGE_TOKEN` set (see docs/META_SETUP.md):
- Reels are published straight to Facebook through the official Graph API, scheduled, with Meta's AI label switched on.
- The card is scheduled through Buffer. An hourly job labels it AI-made once it goes live.
- The hourly job also posts the affiliate first comment on every post.
- **Pinning** that comment is the one step left for you. Meta has no public API to pin comments.

Without the token, the Reels land in Buffer as drafts and the Quality Gate lists the manual steps.

## Content library (posts without an LLM)

`library/YYYY-MM.txt` holds pre-written posts, one per line: 1 card + 2 Reels a day from 27 Dec 2026 to 31 Dec 2027.
The daily run uses them first. Order of fallback: library, then the LLM, then the oldest library posts again, then `examples/`.

- Posts that name a holiday, month or season (or start with `!`) stay on their planned day. The rest can move up to 14 days earlier, or 5 later, so categories that earn more views run sooner.
- `state/library_used.json` records what has been posted, so nothing repeats.
- To edit or add posts, change the text file and run `python -m alm.library`. It checks every line against the same rules as a live post.
