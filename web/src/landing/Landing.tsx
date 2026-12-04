import { ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";

import { fetchStatus } from "@/lib/api";
import { SHOWCASE, openApp } from "@/lib/router";
import { cn } from "@/lib/utils";
import { AskBox } from "./AskBox";
import { CORPUS_FALLBACK } from "./content";
import { Corpus } from "./Corpus";
import { ParticleField } from "./ParticleField";
import { RunLocally } from "./RunLocally";
import { Proof } from "./Proof";
import { Replay } from "./Replay";
import { Street } from "./Street";

function Mark({ className }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 16 16" className={cn("h-4 w-4 shrink-0", className)}>
      <rect x="2" y="2" width="2.5" height="12" rx="1.25" fill="var(--color-accent)" />
      <rect x="6.75" y="5" width="2.5" height="9" rx="1.25" fill="var(--color-src-coldata)" />
      <rect x="11.5" y="8" width="2.5" height="6" rx="1.25" fill="var(--color-community)" />
    </svg>
  );
}

function Nav() {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <header className="fixed inset-x-0 top-3 z-50 px-3 sm:top-4 sm:px-6">
      <nav
        aria-label="Main"
        className={cn(
          "mx-auto flex h-14 max-w-[1240px] items-center justify-between gap-3 rounded-full border pl-4 pr-1.5 sm:pl-5",
          "transition-[background-color,border-color,box-shadow] duration-500",
          scrolled
            ? "border-line-strong bg-surface/90 shadow-[0_16px_40px_-20px_rgba(0,0,0,0.9)] backdrop-blur-md"
            : "border-transparent bg-transparent",
        )}
      >
        <a href={import.meta.env.BASE_URL} className="flex min-h-11 items-center gap-2.5 font-serif text-[17px] font-medium tracking-[-0.01em] text-text">
          <Mark />
          Cite Columbus
        </a>
        <div className="flex items-center gap-1">
          <a href="#replay" className="hidden min-h-11 items-center rounded-full px-4 text-sm text-muted transition-colors hover:text-text sm:flex">
            How it works
          </a>
          <a href="#street" className="hidden min-h-11 items-center rounded-full px-4 text-sm text-muted transition-colors hover:text-text md:flex">
            High Street
          </a>
          <button
            type="button"
            onClick={() => openApp()}
            className="flex min-h-11 items-center gap-1.5 rounded-full bg-accent px-5 text-sm font-medium text-bg transition-colors hover:bg-accent-hover"
          >
            Ask a question
          </button>
        </div>
      </nav>
    </header>
  );
}

function Hero({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  return (
    <section aria-labelledby="hero-title" className="relative isolate flex min-h-dvh flex-col overflow-hidden">
      <div className="hero-field absolute inset-0 -z-10">
        <ParticleField counts={counts} />
      </div>

      <div className="mx-auto flex w-full max-w-[1240px] flex-1 flex-col justify-center px-4 pb-24 pt-32 sm:px-8">
        <h1
          id="hero-title"
          className="font-serif text-[clamp(3.1rem,8.6vw,6rem)] font-medium leading-[0.98] tracking-[-0.035em] text-text"
        >
          <span className="rise block" style={{ animationDelay: "60ms" }}>
            Ask Columbus.
          </span>
          <span className="rise block" style={{ animationDelay: "180ms" }}>
            Get the <span className="text-accent">receipts.</span>
          </span>
        </h1>
        <p
          className="rise mt-6 max-w-[34rem] text-lg leading-relaxed text-muted sm:text-xl"
          style={{ animationDelay: "300ms" }}
        >
          Plain-English answers from {total.toLocaleString()} city records and resident posts. Every
          claim cites the record it came from.
        </p>
        <AskBox className="rise mt-9 w-full max-w-[44rem]" />
      </div>

      <a
        href="#replay"
        className="group mx-auto mb-8 flex min-h-11 flex-col items-center gap-2 text-[13px] text-subtle transition-colors hover:text-muted"
      >
        Scroll to watch one get answered
        <span aria-hidden className="scroll-cue block h-8 w-px bg-line-strong" />
      </a>
    </section>
  );
}

function Close({ counts }: { counts: Record<string, number> }) {
  return (
    <section aria-labelledby="close-title" className="relative isolate overflow-hidden">
      <div aria-hidden className="close-glow absolute inset-0 -z-10" />
      <div className="close-field absolute inset-0 -z-10">
        <ParticleField counts={counts} />
      </div>
      <div className="mx-auto max-w-[1240px] px-4 py-32 sm:px-8 lg:py-44">
        <h2
          id="close-title"
          className="max-w-[14ch] font-serif text-[clamp(2.5rem,6vw,5rem)] font-medium leading-[1.0] tracking-[-0.032em] text-balance text-text"
        >
          What do you want to know about Columbus?
        </h2>
        <AskBox className="mt-10 max-w-[44rem]" />
        <button
          type="button"
          onClick={() => openApp()}
          className="group mt-8 inline-flex min-h-11 items-center gap-2 text-sm text-muted transition-colors hover:text-text"
        >
          Or open the full app, with filters and sources
          <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
        </button>
      </div>
    </section>
  );
}

function Footer() {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto flex max-w-[1240px] flex-col gap-4 px-4 py-10 text-[13px] leading-relaxed text-subtle sm:flex-row sm:items-center sm:justify-between sm:px-8">
        <span className="flex items-center gap-2.5 font-serif text-[15px] text-muted">
          <Mark />
          Cite Columbus
        </span>
        <p className="max-w-[60ch]">
          Summarizes public records. Not legal advice; confirm against the linked original before
          acting. Built for CSE 5914 Knowledge Based Systems.{" "}
          <a
            href="https://github.com/jalenfran/capstone"
            className="text-muted underline decoration-line-strong underline-offset-4 transition-colors hover:text-text hover:decoration-accent"
          >
            Source on GitHub
          </a>
          .
        </p>
      </div>
    </footer>
  );
}

export default function Landing() {
  const [counts, setCounts] = useState<Record<string, number>>(CORPUS_FALLBACK);
  const [live, setLive] = useState(false);

  useEffect(() => {
    // The showcase build has no API; it shows the counts from the last index.
    if (SHOWCASE) return;
    const controller = new AbortController();
    fetchStatus(controller.signal)
      .then((status) => {
        if (status.index.exists && Object.keys(status.index.sources).length > 0) {
          setCounts(status.index.sources);
          setLive(true);
        }
      })
      .catch(() => {
        // The fallback counts are already on screen; the page works without the API.
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    document.title = "Cite Columbus — Ask the city's records";
  }, []);

  return (
    <div className="min-h-dvh bg-bg">
      <a
        href="#hero-title"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:text-text"
      >
        Skip to the question
      </a>
      <Nav />
      <main>
        <Hero counts={counts} />
        <Replay />
        <Street />
        <Proof />
        <Corpus counts={counts} live={live} />
        <Close counts={counts} />
      </main>
      <Footer />
      <RunLocally />
    </div>
  );
}
