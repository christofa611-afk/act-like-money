# Facebook Safety Guardrails: how each rule is enforced

Every payload passes `alm/validator.py` before rendering. **Hard** checks block publishing and are sent back to the LLM as rewrite instructions; **soft** checks are listed in the daily Quality Gate. Tests for each rule are in `tests/test_engine.py`.

## Permanent rule: pain to realistic solution (100% of posts)

| Requirement | Check (`validator.py`) | Type |
|---|---|---|
| Specific, relatable pain | Schema requires `pain_point.statement` + `real_world_scenario`; `pain_specific` needs a number or a concrete moment (payday, rent, bill, checkout...) | Hard |
| Actionable solution | `actionable_steps`: every step starts with a verb | Hard |
| Realistic math | `math_present`; for Format A `math_reconciles` (income minus expenses must equal the result) | Hard |
| No get-rich-quick | `no_get_rich_claims`: "get rich", "guaranteed" (negations like "not guaranteed" are allowed), "risk-free", "double your money", "quit your job", "free money", "x% returns"... | Hard |

## A. AI content disclosure and labelling

| Rule | Implementation |
|---|---|
| Label photoreal AI visuals | `visual_type = ai_generated_photoreal` sets `ai_label_required = true` |
| Label realistic synthetic voice | `voice_type = synthetic_neutral_narration` sets the label when `compliance.label_synthetic_narration` is `true` (default, conservative). Cloned or impersonating voices are banned outright (`no_voice_impersonation`) |
| Exemptions | Format A (`typography_only`) and real stock B-roll with AI-assisted scripting are exempt; the reason is written to `ai_label_reason` |
| Buffer labelling protocol | Buffer's Facebook metadata has no AI-label field, so labelled posts are created with `saveToDraft: true` (`publish_mode = draft_for_ai_label`) and the Quality Gate tells you to schedule the draft and switch on Meta's AI label in Business Suite. A third-party report says Graph API v27.0 (Nov 2026) accepts `is_ai_generated` on `POST /{page-post-id}`, edit-only; it isn't verified against Meta's own docs, so `publishing.use_graph_ai_label_edit` stays `false` |

## B. Originality and anti-"AI slop"

| Rule | Implementation |
|---|---|
| Meaningful Enhancement | Schema requires `original_framing`, `custom_math`, `dynamic_editing`, `distinct_value`; `meaningful_enhancement` rejects empty or generic answers |
| No factory templates | `hook_not_repeated`: hook must be under 78% similar to any hook from the last 30 days; prompts receive the recent-hook list. Pain category rotates and won't repeat within 2 days per format |
| No scraped clips | Footage comes only from Pexels/Pixabay licensed stock, never TikTok/YouTube. YouTube transcripts are used only for studying hooks |
| Dynamic editing | New clip per beat, hook zoom punch, word-by-word kinetic captions, countdown number slams (`assemble_reel.py`) |
| Same clip not reused | 30-day footage history (`state/footage_history.json`) |

## C. Automation, scheduler and anti-spam

| Rule | Implementation |
|---|---|
| Official endpoints only | Buffer GraphQL + Buffer uploads, Pexels/Pixabay/YouTube official APIs, public RSS. No headless-browser posting, no auto-commenting on other pages, no group sharing |
| No engagement bait | `no_engagement_bait` on every public text field: "comment YES", "type 1 below", "like if", "share in 5 seconds", "share if", "tag someone", "1 like =", "react with", "don't scroll"... |
| Genuine discussion prompt | `discussion_prompt_question`: an open question ending in "?" |
| No links in the post | `no_links_in_post`: any URL, `www.`, bare domain, "selar" or "link in bio" in caption, hashtags, on-screen text or voiceover is blocked. The link exists only in `affiliate.pinned_comment` |
| First-comment callout | `first_comment_callout` must appear in the caption. The matcher makes it honest: "Full step-by-step toolkit..." only for a direct match, otherwise "Working on the income side too? A beginner guide is linked in the first comment below." |
| No deceptive teasers | Open loops must be paid off in the same post (prompt rule); countdown must reach 1 (`countdown_descending`) |

## D. Misinformation, impersonation and IP

| Rule | Implementation |
|---|---|
| No fake advisors/officials | `no_impersonation`: "as a licensed/certified financial...", "I'm a CPA/CFP...", "IRS/HMRC official"... No avatars are generated at all |
| Educational framing | `educational_framing` on `solution.educational_disclaimer`; card footer "Educational example. Not financial advice."; caption ends with the disclaimer |
| Affiliate disclosure | `validate_affiliate`: pinned comment must contain the URL, the word "affiliate", no promises, no bait |
| Licensed media only | Pexels/Pixabay footage (watermark-free licence). Music: put only commercially cleared tracks you hold a licence for in `assets/music/`; leave it empty for voice-only Reels. Font: Inter (SIL OFL, licence included) |
| Pre-Publish Human Quality Gate | `out/quality_gate.md` daily: resolution, duration, measured loudness, footage sources, AI-label action, pinned comment text and check counts, sent to `ALERT_WEBHOOK_URL` and the Actions job summary |

## Affiliate products: what they actually are

Read from each Selar page on 2026-12-17 (seller Click 47). None of the six is a budgeting or debt product; all are income-side:

| URL | Product | Direct match for |
|---|---|---|
| selar.com/8c0n588438 | Online Money: beginner guide to online income | `income_gap_side_income` |
| selar.com/i2wz2l5841 | Cash Smasher Secrets: extra income streams | `income_gap_side_income`, `irregular_income` |
| selar.com/f99y67v70h | Small Business Systems kit | `small_business_side_hustle`, `irregular_income` |
| selar.com/sj6un2sr54 | Internet Marketing Bible | `small_business_side_hustle` |
| selar.com/91j893378q | YouTube Success Blueprint | `content_creator_income` |
| selar.com/539497q11t | Full Video Creation Prompt Pack | `content_creator_income` |

Budgeting, debt and savings posts get a **bridge** match ("once the budget is as tight as it can go, the next lever is income") instead of claiming the product solves that pain. Selling an income guide as a budgeting toolkit would be the kind of deceptive teaser rule C bans. If you add budgeting/debt products later, add them to `config/affiliates.json` with high `pain_weights` for those categories and they'll become direct matches.
