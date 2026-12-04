import { useSyncExternalStore } from "react";

/**
 * Two routes do not justify a router dependency: `/` is the landing page and
 * `/ask` is the app. This is the whole of it.
 *
 * A question asked on the landing page travels to `/ask` in `history.state`,
 * never in the URL. The question does not belong where proxy and server access
 * logs keep it (the same reason `/api/ask` is a POST).
 */

export const ASK_PATH = "/ask";

export interface RouteState {
  question?: string;
}

const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("popstate", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("popstate", listener);
  };
}

export function usePath(): string {
  return useSyncExternalStore(subscribe, () => window.location.pathname);
}

export function navigate(path: string, state: RouteState = {}) {
  window.history.pushState(state, "", path);
  window.scrollTo(0, 0);
  listeners.forEach((l) => l());
}

/** Read the question handed over by `navigate`, once. */
export function takeHandoffQuestion(): string | null {
  const state = window.history.state as RouteState | null;
  const question = state?.question?.trim();
  if (!question) return null;
  // Clear it so a reload or a back-and-forward does not ask it again.
  window.history.replaceState({}, "");
  return question;
}

/**
 * True in the GitHub Pages build: a static showcase with no backend behind it.
 * Nothing there can answer, so every "ask" opens the run-it-locally panel.
 */
export const SHOWCASE = import.meta.env.VITE_SHOWCASE === "1";
export const RUN_LOCALLY_EVENT = "cite:run-locally";

/** Open the app, optionally with a question to run. */
export function openApp(question?: string) {
  const q = question?.trim() ?? "";
  if (SHOWCASE) {
    window.dispatchEvent(new CustomEvent<string>(RUN_LOCALLY_EVENT, { detail: q }));
    return;
  }
  navigate(ASK_PATH, q ? { question: q } : {});
}

/** Send a question to the app. Empty questions just stay put. */
export function askQuestion(question: string) {
  if (question.trim()) openApp(question);
}
