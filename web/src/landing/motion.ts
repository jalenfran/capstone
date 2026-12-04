import { useEffect, useLayoutEffect, useRef } from "react";

export const clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));

/** Where `p` sits between `a` and `b`, as 0..1. */
export const range = (p: number, a: number, b: number) => clamp((p - a) / (b - a));

/** Exponential ease-out: fast arrival, long settle. The page's one curve. */
export const easeOut = (t: number) => (t >= 1 ? 1 : 1 - 2 ** (-10 * t));

export const easeInOut = (t: number) =>
  t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;

export function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Scroll progress through a tall section, 0 when its top meets the top of the
 * viewport and 1 when its bottom meets the bottom. The section's sticky child
 * stays on screen for that whole distance, so progress is the scrub position.
 *
 * Reports through a callback on animation frames instead of React state, so a
 * section decides for itself what is cheap enough to re-render. With reduced
 * motion it reports 1 once: every end state, no scrubbing.
 */
export function useScrollProgress<T extends HTMLElement>(onProgress: (p: number) => void) {
  const ref = useRef<T>(null);
  const callback = useRef(onProgress);
  useLayoutEffect(() => {
    callback.current = onProgress;
  });

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (prefersReducedMotion()) {
      callback.current(1);
      return;
    }

    let frame = 0;
    const update = () => {
      frame = 0;
      const rect = el.getBoundingClientRect();
      const travel = rect.height - window.innerHeight;
      const p = travel > 0 ? clamp(-rect.top / travel) : rect.top < window.innerHeight ? 1 : 0;
      callback.current(p);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };

    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, []);

  return ref;
}

/** Fire once when an element first scrolls into view. */
export function useInView<T extends HTMLElement>(onEnter: () => void, threshold = 0.35) {
  const ref = useRef<T>(null);
  const callback = useRef(onEnter);
  useLayoutEffect(() => {
    callback.current = onEnter;
  });

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          callback.current();
          observer.disconnect();
        }
      },
      { threshold },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [threshold]);

  return ref;
}

/** Read a colour token, e.g. `--color-src-reddit`, for drawing on a canvas. */
export function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
