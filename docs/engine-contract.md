# Engine contract

For an agent that tests the engine as a black box, without reading `src/`. Everything here is a promise the engine keeps; a mismatch is a finding (see the end).

## What the engine answers

Given one feed post and where the person is in their study, should Cogito show a "hook" into a section of their library, and if so which one? The engine never raises: on any input it returns a decision with a reason and a trace.

**Several posts per screenshot (decided 2026-12-09).** A screenshot can hold several posts: a YouTube grid has 6–12 cards, Instagram or Telegram 2–3 posts. The engine scores them as a batch with the rules below, unchanged: every item gets the same decision it would get alone, and the item with the largest evidence wins, giving one decision per screenshot. This exists in Python (`Engine.evaluate_screen`) but not yet in the CLI or API; until it does, everything you can call is about one post, and nothing about screens is a finding. Getting posts out of a screenshot (the vision model, OCR, boxes) is M4 and not built.

## Interface

```
uv run python -m most ingest <pdf> --subject NAME      # build the library (PDF with a text layer)
uv run python -m most probe "post text" [--topic T] [--formula F ...] [--at TITLE_PART ...] --json
uv run python -m most eval cases --file cases.toml     # run a case set, print metrics and failures
uv run python -m most eval retrieval --file tests/golden/library/cases.toml  # embedding-only Library metrics
```

`--at` marks the sections the person is studying now (case-insensitive substring of the title; repeatable). The data directory is `MOST_DATA_DIR`; the model profile is `MOST_PROFILE` (`fake` — offline bag-of-words embeddings, only for plumbing; real checks need a real embedding profile).

### Output of `probe --json`

```json
{
  "action": "show" | "wait",
  "reason": "ok | no_text | no_library | model_error | below_background | no_peak | short_text | weak_term_only | all_closed",
  "section_id": 12 | null,
  "chunk_id": 345 | null,
  "policy": "v0",
  "prob": 1.0,
  "trace": {
    "query_text": "...",
    "term_hits": [{"term": "rsa", "section_id": 12, "weight": 0.83, "start": 9, "end": 12}],
    "top": [{"section_id": 12, "title": "...", "s": 0.61, "z": 4.2, "w": 1.0, "e": 2.7,
             "best_chunk_id": 345, "page": 87, "route": "embed | term | history | none"}],
    "median_z": 0.4, "peak": 3.8,
    "rules": [{"name": "background | peak | short_text | strong_term | history | text | library | model",
               "passed": true, "detail": "..."}],
    "params": {"z_min": 2.5, "delta": 1.5, "...": "..."}
  }
}
```

Non-finite numbers are `null`. `top` holds at most 10 sections, best first.

## Rules

Definitions, per open section `a` that has text:
- `s_a` — the best cosine between the post and the section's chunks;
- `μ_a`, `σ_a` — mean and spread of `s_a` over 300 neutral posts (`σ_a ≥ sigma_floor`);
- `z_a = (s_a − μ_a) / σ_a`;
- `median_z` over open sections; `peak = max z − median_z`;
- `w_a` — activity weight: 1 for the section the person is at (and its neighbours in the same material), sections marked "I'm here", sections with open tasks; `w_mid` for recently read; `w_min` otherwise; 0 for closed sections. With no progress at all: 1 for the first section of each material, `w_mid` for the rest.

Threshold: `z_eff = z_min`, plus `short_bonus` if the post has fewer than `short_words` content words, plus 1 if fewer than `small_library` sections are open (then the peak rule is skipped).

A section passes by a **route**:
- `embed`: `z_a ≥ z_eff` and `z_a − median_z ≥ delta` (peak rule; skipped for a small library);
- `term`: a dictionary term of that section with weight `≥ strong_term` is in the post (or its formulas), and `z_a ≥ z_min_term`.

Evidence: `e_a = w_a · (1 + z_a − threshold of the route)` for a passing section (the larger of the two if both pass), else 0; plus `lam · Σ e_prev · exp(−Δt / tau_s)` from previous posts (`lam = 0` by default, so history changes nothing).

Decision: show the section with the largest `e`, if `e > 0`; ties go to the larger `w`, then the smaller `section_id`. Otherwise wait with the first matching reason:
1. `weak_term_only` — dictionary hits exist but none is strong;
2. `short_text` — the post is short and the best `z` would pass without the short bonus;
3. `below_background` — the best `z` is below `z_eff`;
4. `no_peak` — otherwise.

Before scoring: an empty post → `no_text`; an empty library → `no_library`; every section closed or without text → `all_closed`; the embedding model failing → `model_error`.

**Term weight** (specificity, in [0, 1]): `idf · rarity`, where `idf = log(N / df) / log(N)` over the library's sections and `rarity = clip((6 − zipf) / 4, 0, 1)` with `zipf` the everyday frequency of the term's rarest word — the highest of its English, German and Russian frequencies (package `wordfreq`). A word is letters of any alphabet (umlauts, ß, Cyrillic), with `'` `’` `-` inside; digits are not words. Terms come from section titles (later also from the model's markup). Matching is case-insensitive, on word boundaries; of overlapping matches the longest wins.

## Properties that must always hold

1. `show` never points to a closed section or to a section not in the library.
2. `show` ⇒ `reason == "ok"`, `trace.top[0].section_id == section_id`, `trace.top[0].e > 0`, its route is not `none`.
3. The same input gives the same output.
4. Raising `z_min` never turns `wait` into `show`.
5. Reordering the library's sections does not change the chosen section.
6. With `lam = 0`, previous posts change nothing.
7. Any Unicode string as a post is handled without an error.
8. Every `wait` has a reason from the list, and for `below_background`, `no_peak`, `short_text` the rule of the same name is marked as failed.

## Case format

```toml
[[case]]
id = "rsa-meme-no-term"
post = "when you lose your private key and realize math doesn't forgive"
topic = ""                         # optional: what a vision model said the post is about
formulas = []                      # optional, LaTeX
at = ["Public-Key Cryptography"]   # optional: where the person is
expect = "Public-Key Cryptography" # exact section title, or "none"
tags = ["no_term"]                 # direct | no_term | trap | off_topic | formula | short | lang
```

Tags: `direct` — the post names the topic; `no_term` — on topic without any title term; `trap` — a topic word used in an unrelated sense (a cosine meme vs Fourier series, "The Matrix", a python snake); `off_topic` — nothing to do with study; `formula` — the hook is a formula; `short` — under 8 content words; `lang` — not in the library's language.

## Reporting a finding

One line per finding in `docs/engine-review.md`: case or property, expected, got, verdict (`engine bug` / `contract unclear` / `wrong expectation`), what was changed.
