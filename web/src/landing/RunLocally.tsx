import { Check, Copy, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { RUN_LOCALLY_EVENT } from "@/lib/router";
import { cn } from "@/lib/utils";

const REPO = "https://github.com/jalenfran/capstone";

// The same steps as the README's quick start, so the two never disagree.
const COMMANDS = `git clone ${REPO}.git
cd capstone
make setup && make up
make corpus-download && make index
make dev`;

/**
 * The showcase build (GitHub Pages) has no backend: the index and the language
 * model run on the visitor's own machine. Rather than a dead box, asking opens
 * this sheet, which keeps the question and shows how to get an answer to it.
 */
export function RunLocally() {
  const ref = useRef<HTMLDialogElement>(null);
  const [question, setQuestion] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const open = (e: Event) => {
      setQuestion((e as CustomEvent<string>).detail);
      setCopied(false);
      ref.current?.showModal();
    };
    window.addEventListener(RUN_LOCALLY_EVENT, open);
    return () => window.removeEventListener(RUN_LOCALLY_EVENT, open);
  }, []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(COMMANDS);
      setCopied(true);
    } catch {
      // Clipboard can be blocked; the commands stay selectable on screen.
    }
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="run-title"
      onClick={(e) => {
        // A click on the backdrop (the dialog element itself) closes it.
        if (e.target === ref.current) ref.current?.close();
      }}
      className={cn(
        "run-sheet m-auto w-[min(40rem,calc(100vw-32px))] rounded-2xl border border-line-strong bg-surface p-0 text-text",
        "shadow-[0_40px_80px_-32px_rgba(0,0,0,0.9)] backdrop:bg-bg/75",
      )}
    >
      <div className="p-6 sm:p-8">
        <div className="flex items-start justify-between gap-4">
          <h2 id="run-title" className="font-serif text-[1.75rem] font-medium leading-tight tracking-[-0.02em] text-balance">
            Cite Columbus runs on your own machine.
          </h2>
          <button
            type="button"
            onClick={() => ref.current?.close()}
            aria-label="Close"
            className="-mr-2 -mt-1 flex h-11 w-11 shrink-0 items-center justify-center rounded-md text-muted transition-colors hover:bg-raised hover:text-text"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-3 text-base leading-relaxed text-muted">
          This page is a showcase. Answers come from the city&rsquo;s records indexed in
          Elasticsearch and a language model in Ollama, both running locally, so there is no
          server here to ask. Setup takes about twenty minutes, most of it building the search index.
        </p>

        {question && (
          <p className="mt-5 rounded-lg border border-accent/30 bg-accent-dim/40 px-4 py-3 font-serif text-[17px] leading-snug text-text">
            {question}
          </p>
        )}

        <div className="mt-5 overflow-hidden rounded-lg border border-line bg-bg">
          <div className="flex items-center justify-between border-b border-line px-4 py-1.5">
            <span className="text-[13px] text-muted">Terminal</span>
            <button
              type="button"
              onClick={() => void copy()}
              className="flex min-h-9 items-center gap-1.5 rounded-md px-2 text-[13px] text-muted transition-colors hover:text-text"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-accent" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="tabular overflow-x-auto px-4 py-3 text-[13px] leading-relaxed text-prose">{COMMANDS}</pre>
        </div>

        <p className="mt-3 text-[13px] leading-relaxed text-subtle">
          Needs Python 3.11+, Node 18+ and Docker. Ollama is optional: without it, answers quote
          the records instead of writing prose.
        </p>

        <div className="mt-6 flex flex-wrap items-center gap-3">
          <a
            href={`${REPO}#quick-start`}
            className="inline-flex min-h-11 items-center rounded-full bg-accent px-5 text-sm font-medium text-bg transition-colors hover:bg-accent-hover"
          >
            Read the setup guide
          </a>
          <a
            href={REPO}
            className="inline-flex min-h-11 items-center rounded-full border border-line-strong px-5 text-sm text-muted transition-colors hover:border-accent hover:text-text"
          >
            View on GitHub
          </a>
        </div>
      </div>
    </dialog>
  );
}
