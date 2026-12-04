import { useEffect, useRef } from "react";

import { SOURCE_ORDER } from "@/lib/sources";
import { cn } from "@/lib/utils";
import { prefersReducedMotion, token } from "./motion";

interface Particle {
  x: number;
  y: number;
  hx: number;
  hy: number;
  vx: number;
  vy: number;
  size: number;
  phase: number;
  color: number;
}

/**
 * The corpus as a field of particles, one colour per source, in proportion to
 * how many passages each source holds. It drifts on a slow flow field and
 * leans toward the pointer, so the records feel close enough to touch.
 */
export function ParticleField({
  counts,
  className,
}: {
  counts: Record<string, number>;
  className?: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const countsKey = SOURCE_ORDER.map((s) => counts[s] ?? 0).join(",");

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;

    const colors = SOURCE_ORDER.map((s) => token(`--color-src-${s}`));
    const weights = countsKey.split(",").map(Number);
    const total = weights.reduce((a, b) => a + b, 0) || 1;
    // Every source gets a visible handful, however small it is.
    const pickColor = () => {
      let r = Math.random() * total;
      for (let i = 0; i < weights.length; i++) {
        r -= Math.max(weights[i], total * 0.006);
        if (r <= 0) return i;
      }
      return 0;
    };

    let w = 0;
    let h = 0;
    let particles: Particle[] = [];
    const pointer = { x: -9999, y: -9999, active: false };

    const seed = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = canvas.getBoundingClientRect();
      w = rect.width;
      h = rect.height;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Most motes gather in a loose cluster right of the headline; the rest
      // are scattered, so the field reads as a body of records, not noise.
      const wide = w >= 1024;
      const cx = wide ? w * 0.74 : w * 0.5;
      const cy = wide ? h * 0.46 : h * 0.62;
      const gauss = () => (Math.random() + Math.random() + Math.random() - 1.5) / 1.5;
      const n = Math.round(Math.min(4200, Math.max(1200, (w * h) / 300)));
      particles = Array.from({ length: n }, (_, i) => {
        const clustered = i % 5 < 3;
        const hx = clustered ? cx + gauss() * w * (wide ? 0.2 : 0.42) : Math.random() * w;
        const hy = clustered ? cy + gauss() * h * 0.34 : Math.random() * h;
        return {
          x: hx,
          y: hy,
          hx,
          hy,
          vx: 0,
          vy: 0,
          size: Math.random() < 0.1 ? 2.8 : 1.5 + Math.random() * 0.9,
          phase: Math.random() * Math.PI * 2,
          color: pickColor(),
        };
      });
      particles.sort((a, b) => a.color - b.color);
    };

    const draw = (t: number) => {
      ctx.clearRect(0, 0, w, h);
      let current = -1;
      for (const p of particles) {
        if (p.color !== current) {
          current = p.color;
          ctx.fillStyle = colors[current];
        }
        const dx = p.x - pointer.x;
        const dy = p.y - pointer.y;
        const near = pointer.active ? Math.max(0, 1 - Math.hypot(dx, dy) / 200) : 0;
        ctx.globalAlpha = Math.min(1, 0.42 + 0.4 * (0.5 + 0.5 * Math.sin(t * 0.0012 + p.phase)) + near * 0.6);
        const s = p.size + near * 2;
        ctx.fillRect(p.x - s / 2, p.y - s / 2, s, s);
      }
      ctx.globalAlpha = 1;
    };

    const step = (t: number) => {
      for (const p of particles) {
        // A slow, smooth flow field: neighbours move together, like a current.
        const angle =
          Math.sin(p.x * 0.0021 + t * 0.00011) * 1.7 + Math.cos(p.y * 0.0027 - t * 0.00009) * 1.3;
        p.vx += Math.cos(angle) * 0.012;
        p.vy += Math.sin(angle) * 0.012;

        if (pointer.active) {
          const dx = pointer.x - p.x;
          const dy = pointer.y - p.y;
          const d = Math.hypot(dx, dy);
          if (d < 240 && d > 1) {
            const pull = (1 - d / 240) * 0.06;
            p.vx += (dx / d) * pull;
            p.vy += (dy / d) * pull;
          }
        }

        // A weak spring home keeps the cluster's shape while it shimmers.
        p.vx += (p.hx - p.x) * 0.0009;
        p.vy += (p.hy - p.y) * 0.0009;

        p.vx *= 0.94;
        p.vy *= 0.94;
        p.x += p.vx;
        p.y += p.vy;
      }
    };

    seed();

    if (prefersReducedMotion()) {
      draw(0);
      return;
    }

    let frame = 0;
    let visible = true;
    const loop = (t: number) => {
      step(t);
      draw(t);
      frame = visible ? requestAnimationFrame(loop) : 0;
    };
    frame = requestAnimationFrame(loop);

    const onPointer = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      pointer.x = e.clientX - rect.left;
      pointer.y = e.clientY - rect.top;
      pointer.active = pointer.y > -40 && pointer.y < rect.height + 40;
    };
    const onLeave = () => {
      pointer.active = false;
    };

    // Stop drawing while the hero is off screen.
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible && !frame) frame = requestAnimationFrame(loop);
    });
    observer.observe(canvas);

    const resize = new ResizeObserver(() => seed());
    resize.observe(canvas);

    window.addEventListener("pointermove", onPointer, { passive: true });
    document.addEventListener("pointerleave", onLeave);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      resize.disconnect();
      window.removeEventListener("pointermove", onPointer);
      document.removeEventListener("pointerleave", onLeave);
    };
  }, [countsKey]);

  return <canvas ref={canvasRef} aria-hidden className={cn("block h-full w-full", className)} />;
}
