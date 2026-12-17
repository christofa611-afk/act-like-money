TASK: Write today's FORMAT A post: "The High-Contrast Financial Breakdown Card" (1080x1350 PNG, typography only).

DATE: {{date}}   SLOT: {{slot}}   REGION FOCUS: {{region_focus}}   CURRENCY: {{currency}}
PAIN CATEGORY TO COVER: {{pain_category}}

TODAY'S RESEARCH BRIEF (real questions people are asking right now):
{{research_brief}}

PERFORMANCE NOTES FROM THE ANALYTICS LOOP:
{{optimization_notes}}

HOOKS ALREADY USED IN THE LAST 30 DAYS (do not repeat or closely paraphrase):
{{recent_hooks}}

CARD LAYOUT YOU ARE WRITING FOR
- Background matte slate-navy #2C3540, white sans-serif type, accent numbers in warm gold #F5B041 (positive results can be emerald #2ECC71).
- Top: headline (max ~70 chars), e.g. "How a $3,200 Single-Income Budget Actually Survives 2026" or "The Real Cost of Starting Over at 42".
- Subheadline: one line of context (who, where, what assumption).
- Middle: 4 to 9 itemised line items with amounts (solution.realistic_math.line_items). Mark 1 to 3 key lines with "highlight": true so they render in gold.
- A result line (result_label + result_amount), e.g. "Left for savings: $214".
- highlight_number: the single number the eye should land on, e.g. "$214/mo".
- Bottom "Actionable Step" bar (actionable_step): one concrete thing to do this week, starting with a verb.
- badge_text is always "ACT LIKE MONEY".

RULES FOR THIS FORMAT
- The line items MUST add up: income minus expenses = result (or the sum of savings items = result). Use whole numbers.
- Assumptions must be stated (household size, city tier, pay frequency).
- creative.kind = "breakdown_card". Set compliance.visual_type = "typography_only" and compliance.voice_type = "none". Do not include "voiceover" or "broll".
- caption.body: 3 short paragraphs. P1 = the pain moment. P2 = walk through the math in words. P3 = the one habit to start. End with the first_comment_callout text and then the discussion_prompt.
- 3 to 5 hashtags, mixing one broad (#PersonalFinance) with specific ones (#SingleIncome, #BudgetingTips, #StartingOver40, #PaycheckToPaycheck).
- seo.alt_text describes the card for screen readers, including the key numbers.

MATH FORMAT (the validator recomputes it):
- Budget style: first line item = take-home pay as a POSITIVE number; every cost after it as a NEGATIVE number. result_amount = the exact sum of all line items.
- Savings style (every item positive, e.g. monthly savings from each fix): result_amount = the exact sum of the items.
- Before answering, add the numbers up yourself and make sure result_amount matches exactly. Do not include items that are not part of the sum.

JSON SCHEMA:
{{schema}}
