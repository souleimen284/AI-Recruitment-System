import { useEffect, useRef } from "react";
import type { CallState, InterviewController } from "./controller";

/**
 * The one bold element of the call: a ring of light that breathes with whoever is talking.
 * Door blue when the AI speaks (driven by its real audio), bougainvillea when the candidate
 * speaks (driven by the microphone), a slow orbit while the AI is thinking.
 */
export default function VoiceRing({ controller, state }: { controller: InterviewController; state: CallState }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    const el = canvas.current!;
    const ctx = el.getContext("2d")!;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;
    let colour = [120, 170, 220];
    let energy = 0;
    const blue = [110, 176, 240], bloom = [232, 92, 150], idle = [150, 175, 200];

    const draw = (t: number) => {
      const dpr = window.devicePixelRatio || 1;
      const size = Math.min(el.clientWidth, el.clientHeight);
      if (el.width !== Math.round(size * dpr) || el.height !== Math.round(size * dpr)) {
        el.width = Math.round(size * dpr);
        el.height = Math.round(size * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size, size);

      const s = stateRef.current;
      const userTurn = s === "user_speaking" || s === "user_paused" || s === "manual";
      const target = s === "ai_speaking" ? blue : userTurn ? bloom : idle;
      colour = colour.map((c, i) => c + (target[i] - c) * 0.08);
      const level = s === "ai_speaking" ? controller.aiLevel : userTurn || s === "listening" ? controller.userLevel : 0;
      energy += ((reduced ? 0 : level) - energy) * 0.25;

      const cx = size / 2, cy = size / 2;
      const base = size * 0.25; // leaves room for the halo and the wobble inside the square
      const [r, g, b] = colour.map(Math.round);

      // Soft halo that swells with the voice.
      const halo = ctx.createRadialGradient(cx, cy, base * 0.6, cx, cy, base * (1.5 + energy * 0.45));
      halo.addColorStop(0, `rgba(${r},${g},${b},${0.2 + energy * 0.25})`);
      halo.addColorStop(1, `rgba(${r},${g},${b},0)`);
      ctx.fillStyle = halo;
      ctx.beginPath();
      ctx.arc(cx, cy, size / 2, 0, Math.PI * 2);
      ctx.fill();

      // Three rings, each wobbling at its own rhythm with the voice.
      for (let k = 0; k < 3; k++) {
        ctx.beginPath();
        const points = 120;
        for (let i = 0; i <= points; i++) {
          const a = (i / points) * Math.PI * 2;
          const wobble = reduced ? 0 :
            Math.sin(a * (3 + k) + t / (520 - k * 90)) * (2 + energy * 16) +
            Math.sin(a * (5 + k * 2) - t / (700 + k * 130)) * energy * 10;
          const breathe = reduced ? 0 : Math.sin(t / 1400 + k) * 2.5;
          const radius = base + k * 7 + wobble + breathe + energy * 14;
          const x = cx + Math.cos(a) * radius, y = cy + Math.sin(a) * radius;
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = `rgba(${r},${g},${b},${0.85 - k * 0.27})`;
        ctx.lineWidth = 2.2 - k * 0.5;
        ctx.stroke();
      }

      // Thinking: a bright point orbiting the ring.
      if (s === "waiting" || s === "preparing") {
        const a = reduced ? -Math.PI / 2 : t / 380;
        ctx.fillStyle = `rgba(${r},${g},${b},0.95)`;
        ctx.beginPath();
        ctx.arc(cx + Math.cos(a) * (base + 7), cy + Math.sin(a) * (base + 7), 4, 0, Math.PI * 2);
        ctx.fill();
      }

      // Core.
      const core = ctx.createRadialGradient(cx, cy - base * 0.3, 0, cx, cy, base * 0.92);
      core.addColorStop(0, `rgba(${r},${g},${b},${0.32 + energy * 0.3})`);
      core.addColorStop(1, `rgba(${r},${g},${b},0.04)`);
      ctx.fillStyle = core;
      ctx.beginPath();
      ctx.arc(cx, cy, base * 0.92, 0, Math.PI * 2);
      ctx.fill();

      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [controller]);

  return (
    <div className="relative w-full aspect-square">
      <canvas ref={canvas} className="absolute inset-0 w-full h-full" aria-hidden />
    </div>
  );
}
