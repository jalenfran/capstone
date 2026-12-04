# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Columbus, Ohio residents with a concrete question about their city: what is
being built on their street, whether a rezoning passed, how a restaurant did on
its health inspection, what a landlord or a neighborhood is like. They are not
expected to know what Legistar, a file number, or an area commission is. The
landing page speaks to them first; the method sits further down for reviewers
(CSE 5914 Knowledge Based Systems).

## Product Purpose

Cite Columbus answers plain-English questions about the City of Columbus from
its public records, and cites the record behind every claim. Success is a
resident getting a correct, sourced answer in seconds that would otherwise take
an afternoon on columbus.legistar.com and the open-data portal.

## Positioning

It reads the binding record and what residents say, and keeps the two apart:
official records and community posts are separate tiers, labelled everywhere,
and a community post is never allowed to quietly contradict an ordinance. Every
claim carries a numbered citation to a specific record.

## Operating Context

- Indexed sources: Columbus City Council ordinances (Legistar, five
  committees), code enforcement and building permits (Columbus Open Data), liquor
  permit notices, Columbus Public Health food inspections, area commission
  listings, and Reddit threads (community tier).
- Runs locally: Elasticsearch in Docker, embeddings and the answer model in
  Ollama. No API keys, no data leaving the machine.
- Sources stream to the screen in ~0.07s; the local model writes the answer in
  8-25s.

## Capabilities and Constraints

- Hybrid retrieval (BM25 + vectors fused with RRF), scope filter
  (all / official / community), adjustable source count and community weight.
- The question never goes in a URL (it would land in access logs).
- Answers summarize public records and are not legal advice.
- Deployment: the app runs locally only. The landing page is also published
  as a static showcase on GitHub Pages (https://jalenfran.github.io/capstone/),
  where asking opens run-it-locally instructions. Copy must not claim a hosted
  app, uptime, or users.

## Evidence on Hand

- Live corpus counts from `/api/status` (38,030 passages at time of writing:
  Council 26,865; Reddit 3,977; inspections 3,925; permits 1,710; liquor 777;
  code enforcement 755; area commissions 21).
- Retrieval eval (`make eval`, 144 questions over 38,030 chunks): hybrid
  Recall@5 0.924 vs 0.854 keyword-only; a relevant resident thread in the top 5
  for 90% of "what do people think" questions.
- Rumor-leak eval (`make eval-leak`, 14 rumor cases + 2 controls): default model
  with the current prompt states a rumor as fact in 0% of answers, neutral and
  leading questions alike.
- Real answers captured from the running system may be shown as labelled
  examples.
- Absent, never to be invented: user counts, testimonials, press, partnerships
  with the City, a public URL.

## Product Principles

1. No citation, no claim.
2. Law and opinion are never blended; the reader always knows which is which.
3. Show the sources first; the answer earns its place after.
4. Measured, not asserted: every number on the page comes from a reproducible
   eval.

## Accessibility & Inclusion

WCAG AA contrast on every text token, 44px tap targets, visible focus, full
keyboard use, and reduced-motion support where every end state remains.
