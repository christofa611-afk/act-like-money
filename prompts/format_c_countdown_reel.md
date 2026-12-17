TASK: Write today's FORMAT C post: "Numbered Countdown / Myth-Buster Reel" (9:16, 1080x1920, 30 to 60 seconds, engineered for 60%+ retention).

DATE: {{date}}   SLOT: {{slot}}   REGION FOCUS: {{region_focus}}   CURRENCY: {{currency}}
PAIN CATEGORY TO COVER: {{pain_category}}

TODAY'S RESEARCH BRIEF:
{{research_brief}}

PERFORMANCE NOTES FROM THE ANALYTICS LOOP:
{{optimization_notes}}

HOOKS ALREADY USED IN THE LAST 30 DAYS (do not repeat or closely paraphrase):
{{recent_hooks}}

WHAT THE VIEWER SEES AND HEARS
- A high-contrast black-pill header at the top for the whole Reel (header_pill), e.g. "7 Money Traps Keeping Single-Income Families Broke in 2026".
- Clean, relatable everyday vertical footage underneath, one new clip per countdown item.
- A big number for each item, counting DOWN (e.g. 5, 4, 3, 2, 1), with the trap/myth and its realistic fix.
- Warm Edge-TTS narration; word-by-word kinetic captions are generated automatically.

RETENTION ENGINEERING (validator checks these)
- 0 to 2.5s: pattern-interrupt visual (hook.pattern_interrupt_visual) + hook.text_overlay.
- First 3s: open-loop curiosity line (hook.open_loop_first_3s), e.g. "Number 1 is the one nobody on one income talks about." It must be paid off by item 1.
- Zero dead air: segments contiguous, no gaps, 2.2 to 3.4 spoken words per second.
- One segment for the intro hook, then one segment per countdown item, then one payoff segment.
- End payoff (end_payoff) must be practical and include the idea "save this for payday" (in natural words, e.g. "Save this for payday and tick off one fix per paycheck.").

RULES FOR THIS FORMAT
- creative.kind = "countdown_reel". 3 to 7 countdown items; "n" counts down to 1.
- Myths must be real misconceptions people hold; fixes must be realistic and specific (amounts, timeframes, which call to make). No "just invest in crypto", no "quit your job".
- voiceover.script_full = all segment voiceovers joined in order. voiceover.engine = "edge-tts", speed 0.98 to 1.03, voice from: {{voices}}.
- broll.queries = unique broll_query values; broll.orientation = "portrait".
- compliance.visual_type = "real_stock_broll"; compliance.voice_type = "synthetic_neutral_narration".
- solution.steps should mirror the countdown fixes; solution.realistic_math shows the combined monthly or yearly impact of the fixes.
- caption.body: header line, then the list in short lines, then first_comment_callout, then discussion_prompt. No URLs.

MATH FORMAT (the validator recomputes it):
- Budget style: first line item = take-home pay as a POSITIVE number; every cost after it as a NEGATIVE number. result_amount = the exact sum of all line items.
- Savings style (every item positive, e.g. monthly savings from each fix): result_amount = the exact sum of the items.
- Before answering, add the numbers up yourself and make sure result_amount matches exactly. Do not include items that are not part of the sum.

JSON SCHEMA:
{{schema}}
