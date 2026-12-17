# Act Like Money: System Architecture

Zero-budget, cloud-executed pipeline. The unattended daily run happens on a free GitHub Actions runner; nothing is stored locally, and rendered media is deleted when the run ends. MCP servers give an interactive agent (Claude Code / Desktop) the same capabilities for research, manual re-renders and queue management.

## 1. Diagram

```mermaid
flowchart TD
    subgraph CRON["GitHub Actions (free runner, 04:15 UTC daily)"]
        HB0[Heartbeat: start]
    end

    subgraph R["1. Research & Trend Intelligence"]
        R1[Reddit RSS: r/personalfinance, r/povertyfinance, r/UKPersonalFinance, r/AusFinance ...]
        R2[Google Trends RSS: US, GB, CA, AU, SG]
        R3[YouTube Data API v3: optional, free quota]
        R4[(MCP: fetch, DuckDuckGo, Reddit, YouTube transcript)]
    end

    subgraph AN["Analytics & SEO Self-Optimization Loop"]
        A1[Buffer API: sent posts + metrics]
        A2[state/optimization.json: category weights, best slots, prompt notes, Page SEO suggestion]
    end

    subgraph ENG["2. Pain-to-Solution Prompt Engine"]
        P1[Pick pain category + region: rotation weighted by analytics]
        P2[Fill Format A / B / C template + master system prompt + JSON Schema]
        P3[Free LLM chain: Groq gpt-oss-120b, then Llama 3.3 70B, then Gemini]
        V{Compliance Gate: validator.py, 30-40 checks}
        FB[(Fallback pool: evergreen pre-validated payloads)]
        AM[Affiliate matcher: 6 Selar links, rotation, pinned comment]
    end

    subgraph MEDIA["3-5. Visuals, Narration, Assembly"]
        C1[Format A: Pillow card 1080x1350 PNG]
        F1[Pexels / Pixabay: portrait 1080x1920+, 24fps+, sharpness check, 30-day no-reuse]
        T1[Edge-TTS neural voice 0.98-1.03x, word timings]
        X1[FFmpeg: 9:16 crop, hook zoom punch, kinetic captions, pill overlays, -14 LUFS, music bed -24 dB + sidechain duck]
    end

    subgraph PUB["6. Publishing & Reliability"]
        B1[Buffer tus upload: uploads.buffer.com]
        B2[Buffer GraphQL createPost: customScheduled FB post / reel]
        B3[AI-label posts: saveToDraft + alert]
        RQ[(Retry queue: re-render + re-queue next run)]
        QG[Pre-Publish Human Quality Gate: job summary + webhook]
        HB1[Heartbeat: done / failures -> GitHub emails on failure]
    end

    HB0 --> A1 --> A2 --> P1
    R1 & R2 & R3 --> P2
    R4 -. interactive .-> P2
    P1 --> P2 --> P3 --> V
    V -- fail: errors fed back, up to 4 tries --> P3
    V -- all tries fail --> FB --> V
    V -- pass --> AM
    AM -- Format A --> C1 --> B1
    AM -- Format B / C --> F1 --> X1
    AM -- Format B / C --> T1 --> X1 --> B1
    B1 --> B2
    B2 -- ai_label_required --> B3
    B2 -- error --> RQ
    B2 & B3 --> QG --> HB1
    B2 -. metrics next day .-> A1
```

## 2. Daily run, step by step

| # | Stage | Code | Self-healing |
|---|---|---|---|
| 1 | Heartbeat + analytics: pull last posts' metrics from Buffer, update category weights, best slots and prompt notes | `alm/analytics.py` | Any error is swallowed; yesterday's optimization file is reused, uploads never stop |
| 2 | Research brief from official RSS/API feeds | `alm/research.py` | Dead feed returns nothing; prompts fall back to evergreen pains |
| 3 | Retry queue: re-render and re-queue anything that failed yesterday (max 4 attempts) | `run_daily.py` | |
| 4 | For A, B, C: build prompt, call LLM, validate, retry with exact errors, then fallback pool | `alm/prompt_engine.py`, `alm/validator.py`, `alm/llm.py` | 3 LLM providers, 4 rewrite attempts, evergreen pool |
| 5 | Affiliate match + pinned comment + honest caption callout | `alm/affiliate_matcher.py` | Cooldown/rotation, best-unused fallback |
| 6 | Render: card (A) or reel (B/C) | `alm/render_card.py`, `alm/assemble_reel.py`, `alm/footage.py` | Footage falls back to 3 generic everyday queries; blurry clips are rejected |
| 7 | Upload to Buffer and schedule for tomorrow's slot (07:30 / 12:15 / 19:30 page time) | `alm/buffer_client.py` | Backoff on 429/5xx; persistent retry queue |
| 8 | Quality Gate summary to the job summary and your webhook; heartbeat `done` | `alm/quality_gate.py` | Separate 16:15 UTC heartbeat job fails loudly if the run didn't finish |

## 3. Automation score: 8/10 (honest)

Fully automatic: research, writing, compliance, matching, rendering, narration, assembly, scheduling, retries, analytics.

Still needs a human each day (about 5 minutes), by design or because no free API exists:
1. **AI label on the two Reels.** Buffer's Facebook metadata has no AI-label field (only `type` and `firstComment`), so those Reels are saved as Buffer drafts. You schedule them and switch on Meta's AI label in Business Suite.
2. **Pinned comment.** Buffer's `firstComment` is not on the Free plan, and no public API pins a Facebook comment. The Quality Gate gives you the exact text to paste and pin.
3. **One look at each Reel** before it goes out (the spec's Human Quality Gate).

On a paid Buffer plan, set `publishing.buffer_first_comment_supported: true` and the comment is posted automatically (you still pin it). If you decide neutral TTS narration is exempt from the label (spec 5A exemption), set `compliance.label_synthetic_narration: false` and the Reels queue fully automatically.

## 4. Capacity on free tiers

| Resource | Free limit (verified Dec 2026) | Daily use |
|---|---|---|
| Buffer Free | 3 channels, 10 scheduled posts per channel; API 150 req/15 min, 600/day, 1,000/channel/month | 3 posts, about 10 to 20 requests |
| Pexels API | 200 req/hour, 20,000/month | 10 to 30 |
| Pixabay API | 100 req/60 s; responses must be cached 24 h (done in `state/footage_cache`) | 10 to 30 |
| Groq / Gemini | per-model free quotas (see each console) | 3 to 12 calls |
| GitHub Actions | free on public repos; 2,000 min/month on private Free accounts | about 8 to 15 min/day (about 450 min/month) |

The 10-post Buffer queue limit is why the run schedules one day ahead instead of a week ahead.
