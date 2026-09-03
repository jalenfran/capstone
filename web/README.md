# Cite Columbus — web front-end

React + TypeScript + Tailwind v4 + Vite. Talks to the FastAPI backend in
`../server/src/cite/api.py`.

```bash
npm install
npm run dev      # :5173, proxies /api to :8000
npm run build    # -> dist/, served by FastAPI in production
```

From the repo root, `make dev` runs the API and this together.

## Design system

Everything is defined as tokens in [`src/index.css`](src/index.css). There are
no ad-hoc colour values anywhere in the components.

**Foundation is zinc; there is exactly one accent** (`--color-accent`, a single
institutional blue) used for interactive affordances and to mark the official
record. `--color-alert` is a *semantic status colour*, not a second brand
colour: it appears in precisely two places, the community-tier rule and the
"this answer rests only on opinion" banner.

**The official/community distinction is not carried by colour.** It is carried
by a monospaced uppercase label and the weight of a left rule, so it survives
greyscale, colour-blindness, and a badly-calibrated projector. Colour reinforces
it; colour is never the only signal.

**Contrast is verified, not assumed.** Every text token is checked against the
darkest surface it can land on (`--color-raised`), not just the page
background — a token that passes on `--color-bg` can still fail inside a card.
All pairs clear WCAG AA for normal text; the measured table is in the comment at
the top of `index.css`.

**Type** is Inter for prose and JetBrains Mono for anything a person would
compare digit by digit — file numbers, dates, counts, scores. The `.label-micro`
class is the workhorse: one shape for "this labels something", so the eye stops
reading section headings as content.

**Spacing** is Tailwind's 4px scale used on even steps (an 8px rhythm).

## Structure

```
src/
  App.tsx               layout composition + the retrieving/streaming state machine
  types.ts              shared types; AskEvent is a discriminated union
  lib/api.ts            typed client; hand-rolled SSE frame parser
  hooks/
    useAsk.ts           ask lifecycle, abort handling
    useStatus.ts        backend health polling
  components/
    TopBar.tsx          wordmark + derived health indicator
    StatusRail.tsx      scope, retrieval controls, corpus breakdown
    Composer.tsx        auto-growing textarea, Enter to send
    AnswerBody.tsx      minimal markdown subset -> React elements (no innerHTML)
    ProvenanceBanner.tsx  states the evidential basis in words
    SourcesPanel.tsx    right rail
    CitationCard.tsx    one source, styled by tier
    EmptyState.tsx      first-run guidance
    ErrorBoundary.tsx   catches render crashes
    ui/                 Button, Segmented, Slider, TierBadge, Skeleton
```

## Two decisions worth knowing

**Why the answer renderer is not a markdown library.** The model emits a narrow
subset — paragraphs, bullets, `**bold**`, `[n]` markers. Handling that with a
full parser would mean shipping an HTML sanitizer too, because the text is
generated from *untrusted retrieved documents*. Rendering the subset directly
into React elements means there is no `dangerouslySetInnerHTML` in the codebase
and no injection surface to get wrong.

**Why `retrieving` and `streaming` are different states.** Retrieval takes about
70ms; generation takes 8–25s. Keeping them separate is what lets the sources
panel fill almost immediately and sit beside a still-writing answer. Collapsing
them into one boolean would throw away the only interesting thing about the
latency profile.
