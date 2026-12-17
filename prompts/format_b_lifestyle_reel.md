TASK: Write today's FORMAT B post: "Lifestyle B-Roll + Bold Hook Overlay Reel" (9:16, 1080x1920, 25 to 45 seconds).

DATE: {{date}}   SLOT: {{slot}}   REGION FOCUS: {{region_focus}}   CURRENCY: {{currency}}
PAIN CATEGORY TO COVER: {{pain_category}}

TODAY'S RESEARCH BRIEF:
{{research_brief}}

PERFORMANCE NOTES FROM THE ANALYTICS LOOP:
{{optimization_notes}}

HOOKS ALREADY USED IN THE LAST 30 DAYS (do not repeat or closely paraphrase):
{{recent_hooks}}

WHAT THE VIEWER SEES AND HEARS
- Sharp, real, everyday vertical stock footage: evening patio lights, grocery aisle, morning coffee, desk budgeting, bus stop, laundry, school run. No faces in close-up, no hands in close-up, no text or logos in the footage.
- Centred bold white text with dark pill/drop-shadow backing. Word-by-word kinetic captions are generated from the voiceover automatically, so on_screen_text is the short bold OVERLAY line for each beat, not the full sentence.
- Warm, natural narration (Edge-TTS neural voice at 0.98x to 1.03x). Write for the ear: contractions, short sentences, natural breath points marked with commas or full stops. No lists read like a robot.

STRUCTURE (segments must be contiguous: each t_start equals the previous t_end; no gaps = zero dead air)
1. 0.0 to 2.5s: HOOK. hook.text_overlay on screen, e.g. "Setting aside $250 from each paycheck at age 30..." The pattern_interrupt_visual describes a hard cut, zoom punch or number slam within 2.5s.
2. 2.5 to ~6s: OPEN LOOP (hook.open_loop_first_3s begins here): the specific pain, said like a real person.
3. Middle beats: the realistic solution with the math said out loud (round numbers, one idea per beat).
4. Final beat: end_payoff, a practical takeaway the viewer can act on this week.
Each segment: 2 to 6 seconds, 2.2 to 3.4 spoken words per second, one broll_query (3 to 6 plain words, e.g. "woman grocery aisle evening").

RULES FOR THIS FORMAT
- creative.kind = "lifestyle_broll_reel". target_duration_s = last segment t_end.
- voiceover.script_full = all segment voiceovers joined in order (exact same words). voiceover.engine = "edge-tts", voiceover.speed between 0.98 and 1.03, voiceover.voice from: {{voices}}.
- broll.queries = the unique broll_query values; broll.orientation = "portrait".
- compliance.visual_type = "real_stock_broll"; compliance.voice_type = "synthetic_neutral_narration".
- compliance.meaningful_enhancement: explain specifically what is original (your framing), the custom math, the editing (cuts per beat, kinetic captions, zoom punches), and the distinct value.
- solution.realistic_math still required (it is used for the on-screen numbers).
- caption.body: hook line, 2 to 3 short paragraphs of value, first_comment_callout, discussion_prompt. No URLs.

MATH FORMAT (the validator recomputes it):
- Budget style: first line item = take-home pay as a POSITIVE number; every cost after it as a NEGATIVE number. result_amount = the exact sum of all line items.
- Savings style (every item positive, e.g. monthly savings from each fix): result_amount = the exact sum of the items.
- Before answering, add the numbers up yourself and make sure result_amount matches exactly. Do not include items that are not part of the sum.

JSON SCHEMA:
{{schema}}
