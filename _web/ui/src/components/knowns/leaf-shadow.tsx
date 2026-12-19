// From Knowns UI (https://ui.knowns.dev/r/leaf-shadow.json, MIT, Copyright (c) 2026 Knowns Lab; LICENSES/knowns-ui-MIT.txt), copied on 2026-12-19 and reviewed. Change it here as our own code.
/** @registry name="leaf-shadow" type="block" title="Leaf Shadow" description="High-contrast dappled sunlight filtering through swaying tree leaves over five tactile surfaces: grass, crayon, pastel, meadow and paper. Zero-dependency WebGL2 shader with Canvas 2D fallback, optional organic edges, pointer breeze & click gusts, offscreen pause, and a still composed frame under reduced motion." */

import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";
import { useLive } from "./use-in-view";
import { BackgroundFrame } from "./background-frame";
import { fitCanvas, resolveRgba, watchTheme } from "./bg-canvas";
import { mulberry32, type BgFocus, type BgMask } from "./bg-utils";
import { createLeafWebGLRenderer, type LeafWebGLRenderer } from "./leaf-shadow-shader";
import {
  boughSway,
  clampDensity,
  clampSoftness,
  clampWind,
  clickGustForce,
  createCanopy,
  leafFlutter,
  mixRgb,
  penumbraBlurPx,
  pointerGust,
  resolvePalette,
  rgbCss,
  shadowBufferSize,
  sunVector,
  type ClickGust,
  type LeafShadowEdge,
  type LeafShadowPalette,
  type LeafShadowVariant,
  type PointerState,
  type Rgb,
} from "./leaf-shadow-utils";

export type { LeafShadowEdge, LeafShadowVariant } from "./leaf-shadow-utils";

export interface LeafShadowProps {
  /** Tactile surface finish. Default "grass" for vivid dappled canopy over directional grass blades. */
  variant?: LeafShadowVariant;
  /** Edge treatment: "bleed" fills edge-to-edge; "organic" feathers ragged grass/crayon/pastel edges over transparent background. Default "bleed". */
  edge?: LeafShadowEdge;
  /** Breeze sway speed and amplitude, 0 to 2. 0 holds still. Default 1. */
  wind?: number;
  /** Canopy leaf coverage, 0.2 to 1. Default 0.58. */
  density?: number;
  /** Penumbra blur and edge feathering, 0 to 1. Default 0.55. */
  softness?: number;
  /** Sunlight direction angle in degrees. Default -35. */
  angle?: number;
  /** Subtle breeze parting on pointer movement and expanding gust wave on click. Off under reduced motion. Default true. */
  interactive?: boolean;
  /** Freezes on a composed dappled frame with no animation loop. */
  paused?: boolean;
  /** Optional CSS colour override for sunlit pockets (hex, rgb, hsl, oklch, or CSS variable). */
  lightColor?: string;
  /** Optional CSS colour override for canopy shadows. */
  shadowColor?: string;
  /** Optional edge fade mask. Default "none" (full-bleed surface). */
  mask?: BgMask;
  /** Optional quiet focus zone behind copy. Default "none". */
  focus?: BgFocus;
  /** Deterministic canopy seed. Default 13. */
  seed?: number;
  /** Optional overlay content rendered above the shadow canvas. */
  children?: ReactNode;
  className?: string;
  style?: CSSProperties;
}

/** Creates an offscreen canvas safely across browsers and test DOMs. */
function makeCanvas(w: number, h: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(w));
  c.height = Math.max(1, Math.round(h));
  return c;
}

/** Detects whether the element sits inside a dark theme scope or dark document root. */
function isDarkScope(el: HTMLElement): boolean {
  if (el.closest(".dark")) return true;
  if (el.closest(".light")) return false;
  return document.documentElement.classList.contains("dark");
}

/**
 * Bakes one full tactile surface plate (sunlit or shaded) for the Canvas 2D fallback renderer.
 * Runs only when WebGL is unavailable (e.g., SSR/happy-dom or software browsers).
 */
function bakeSurfacePlate2D(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  variant: LeafShadowVariant,
  palette: LeafShadowPalette,
  mode: "lit" | "shade",
  seed: number,
): void {
  const rng = mulberry32(seed + (mode === "lit" ? 101 : 709));
  const base = mode === "lit" ? palette.litBase : palette.shadeBase;
  const hi = mode === "lit" ? palette.litHigh : palette.shadeMid;
  const lo = mode === "lit" ? palette.litMid : palette.shadeDeep;

  const grad = ctx.createLinearGradient(0, 0, w, h);
  grad.addColorStop(0, rgbCss(mixRgb(base, hi, mode === "lit" ? 0.28 : 0.14)));
  grad.addColorStop(0.55, rgbCss(base));
  grad.addColorStop(1, rgbCss(mixRgb(base, lo, 0.3)));
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);

  const area = w * h;
  const scale = Math.max(0.65, Math.min(1.6, Math.sqrt(area) / 720));

  if (variant === "paper") {
    const flecks = Math.min(4800, Math.max(900, Math.round(area / 210)));
    for (let i = 0; i < flecks; i++) {
      const x = rng() * w;
      const y = rng() * h;
      const r = (0.5 + rng() * 1.2) * scale;
      ctx.fillStyle = rgbCss(rng() > 0.48 ? hi : lo, 0.08 + rng() * 0.14);
      ctx.fillRect(x, y, r, r);
    }
    const fibers = Math.min(340, Math.max(70, Math.round(area / 3200)));
    ctx.lineCap = "round";
    for (let i = 0; i < fibers; i++) {
      const x = rng() * w;
      const y = rng() * h;
      const len = (5 + rng() * 14) * scale;
      const a = rng() * Math.PI * 2;
      ctx.strokeStyle = rgbCss(rng() > 0.5 ? hi : lo, 0.07 + rng() * 0.1);
      ctx.lineWidth = 0.65 * scale;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + Math.cos(a) * len, y + Math.sin(a) * len);
      ctx.stroke();
    }
    return;
  }

  if (variant === "grass") {
    const blades = Math.min(9600, Math.max(2600, Math.round(area / 78)));
    ctx.lineCap = "round";
    for (let i = 0; i < blades; i++) {
      const x = rng() * w;
      const y = rng() * h;
      const windLean = -0.4 + Math.sin(x * 0.006 + y * 0.004) * 0.28 + (rng() - 0.5) * 0.52;
      const len = (9 + rng() * 16) * scale;
      const dx = Math.sin(windLean) * len;
      const dy = -Math.cos(windLean) * len;
      const bend = (rng() - 0.5) * 4.2 * scale;
      const tone = rng();
      const col = tone < 0.34 ? lo : tone < 0.72 ? mixRgb(base, hi, 0.45) : hi;
      ctx.strokeStyle = rgbCss(col, 0.32 + rng() * 0.5);
      ctx.lineWidth = (0.7 + rng() * 1.1) * scale;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.quadraticCurveTo(x + dx * 0.5 + bend, y + dy * 0.5, x + dx, y + dy);
      ctx.stroke();
    }
    return;
  }

  if (variant === "crayon") {
    const strokes = Math.min(5200, Math.max(1300, Math.round(area / 160)));
    ctx.lineCap = "round";
    for (let i = 0; i < strokes; i++) {
      const x = rng() * w;
      const y = rng() * h;
      const cross = i % 4 === 0;
      const ang = (cross ? 0.54 : -0.66) + (rng() - 0.5) * 0.22;
      const len = (11 + rng() * 24) * scale;
      const col = rng() < 0.48 ? lo : rng() < 0.8 ? base : hi;
      ctx.strokeStyle = rgbCss(col, (cross ? 0.18 : 0.3) + rng() * 0.28);
      ctx.lineWidth = (1.3 + rng() * 2.4) * scale;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len);
      ctx.stroke();
    }
    const tooth = Math.min(5400, Math.max(1100, Math.round(area / 165)));
    for (let i = 0; i < tooth; i++) {
      const x = rng() * w;
      const y = rng() * h;
      const s = (0.7 + rng() * 1.6) * scale;
      ctx.fillStyle = rgbCss(rng() > 0.35 ? hi : lo, 0.16 + rng() * 0.22);
      ctx.fillRect(x, y, s, s);
    }
    return;
  }

  if (variant === "pastel") {
    const clouds = Math.min(130, Math.max(36, Math.round(area / 7000)));
    for (let i = 0; i < clouds; i++) {
      const x = rng() * w;
      const y = rng() * h;
      const r = (24 + rng() * 68) * scale;
      const col = rng() > 0.48 ? hi : lo;
      const g = ctx.createRadialGradient(x, y, 0, x, y, r);
      g.addColorStop(0, rgbCss(col, 0.26));
      g.addColorStop(0.65, rgbCss(col, 0.08));
      g.addColorStop(1, rgbCss(col, 0));
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fill();
    }
    const stipples = Math.min(6200, Math.max(1500, Math.round(area / 130)));
    for (let i = 0; i < stipples; i++) {
      const x = rng() * w;
      const y = rng() * h;
      const r = (0.55 + rng() * 1.45) * scale;
      ctx.fillStyle = rgbCss(rng() > 0.45 ? hi : lo, 0.15 + rng() * 0.22);
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fill();
    }
    return;
  }

  // "meadow": golden-hour painterly grass tufts + tiny wildflowers
  const dabs = Math.min(3400, Math.max(900, Math.round(area / 220)));
  ctx.lineCap = "round";
  for (let i = 0; i < dabs; i++) {
    const x = rng() * w;
    const y = rng() * h;
    const ang = -0.4 + (rng() - 0.5) * 0.8;
    const len = (7 + rng() * 15) * scale;
    ctx.strokeStyle = rgbCss(rng() > 0.42 ? hi : lo, 0.22 + rng() * 0.34);
    ctx.lineWidth = (1.2 + rng() * 2.1) * scale;
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + Math.sin(ang) * len, y - Math.cos(ang) * len);
    ctx.stroke();
  }
  const flowers = Math.min(180, Math.max(40, Math.round(area / 4200)));
  const petals: Rgb[] = [
    [255, 232, 104],
    [255, 250, 230],
    [244, 158, 112],
    [168, 200, 240],
  ];
  for (let i = 0; i < flowers; i++) {
    const x = rng() * w;
    const y = rng() * h;
    const col = petals[Math.floor(rng() * petals.length)]!;
    const r = (1.2 + rng() * 1.8) * scale;
    ctx.fillStyle = rgbCss(col, mode === "lit" ? 0.78 : 0.25);
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  }
}

/** Draws a single pointed botanical leaf silhouette with a fine petiole onto the Canvas 2D fallback shadow mask. */
function drawLeafSilhouette(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  len: number,
  wid: number,
  rot: number,
  curve: number,
): void {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(rot);
  const cShift = wid * curve;
  const petiole = Math.max(1, len * 0.14);
  ctx.translate(petiole, 0);
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.bezierCurveTo(len * 0.24, -wid * 1.02 + cShift, len * 0.68, -wid * 0.86 + cShift * 0.5, len, 0);
  ctx.bezierCurveTo(len * 0.68, wid * 0.84 + cShift * 0.5, len * 0.24, wid * 0.98 + cShift, 0, 0);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

/** Builds an organic ragged edge mask canvas for the Canvas 2D fallback when edge="organic". */
function bakeOrganicMask2D(w: number, h: number, variant: LeafShadowVariant, seed: number): HTMLCanvasElement {
  const mask = makeCanvas(w, h);
  const mctx = mask.getContext("2d");
  if (!mctx) return mask;
  const rng = mulberry32(seed + 4129);
  const padX = Math.round(w * 0.036);
  const padY = Math.round(h * 0.048);
  const iw = Math.max(1, w - padX * 2);
  const ih = Math.max(1, h - padY * 2);

  mctx.fillStyle = "#000";
  mctx.fillRect(padX, padY, iw, ih);

  const bristleLen = variant === "paper" ? Math.max(4, Math.min(w, h) * 0.012) : Math.max(8, Math.min(w, h) * 0.028);
  mctx.strokeStyle = "#000";
  mctx.lineCap = "round";

  const drawFringe = (count: number, x0: number, y0: number, x1: number, y1: number, outX: number, outY: number) => {
    for (let i = 0; i < count; i++) {
      const u = i / Math.max(1, count - 1);
      const bx = x0 + (x1 - x0) * u + (rng() - 0.5) * 3;
      const by = y0 + (y1 - y0) * u + (rng() - 0.5) * 3;
      const len = bristleLen * (0.35 + rng() * 0.85);
      const tilt = (rng() - 0.5) * 0.65;
      mctx.lineWidth = variant === "grass" || variant === "meadow" ? 1 + rng() * 1.4 : 2 + rng() * 2.5;
      mctx.beginPath();
      mctx.moveTo(bx - outX * 4, by - outY * 4);
      mctx.lineTo(bx + (outX + tilt * outY) * len, by + (outY - tilt * outX) * len);
      mctx.stroke();
    }
  };

  const countH = Math.min(480, Math.max(120, Math.round(iw / 2.2)));
  const countV = Math.min(340, Math.max(90, Math.round(ih / 2.2)));
  drawFringe(countH, padX, padY, padX + iw, padY, 0, -1);
  drawFringe(countH, padX, padY + ih, padX + iw, padY + ih, 0, 1);
  drawFringe(countV, padX, padY, padX, padY + ih, -1, 0);
  drawFringe(countV, padX + iw, padY, padX + iw, padY + ih, 1, 0);

  return mask;
}

/**
 * LeafShadow: high-contrast dappled sunlight filtering through swaying tree foliage over five tactile
 * surfaces (grass, crayon, pastel, meadow, paper). Driven by a zero-dependency WebGL2 fragment shader
 * with automatic Canvas 2D fallback, optional organic feathered edges for framed swatches, interactive
 * pointer parting & click breeze waves, offscreen pause, and a single composed frame under reduced motion.
 */
export function LeafShadow({
  variant = "grass",
  edge = "bleed",
  wind = 1,
  density = 0.58,
  softness = 0.55,
  angle = -35,
  interactive = true,
  paused = false,
  lightColor,
  shadowColor,
  mask = "none",
  focus = "none",
  seed = 13,
  children,
  className,
  style,
}: LeafShadowProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const { live, reduced } = useLive(rootRef, paused);

  const wVal = clampWind(wind);
  const dVal = clampDensity(density);
  const sVal = clampSoftness(softness);

  const clockRef = useRef(0);
  const pointerRef = useRef<PointerState>({ x: 0.5, y: 0.5, energy: 0, vx: 0, vy: 0 });
  const targetPointerRef = useRef<{ x: number; y: number; active: boolean }>({ x: 0.5, y: 0.5, active: false });
  const gustsRef = useRef<ClickGust[]>([]);
  const glRendererRef = useRef<LeafWebGLRenderer | null>(null);
  const glAttemptedRef = useRef(false);

  // Clean up WebGL resources only when the component unmounts so prop changes never flash or recompile
  useEffect(() => {
    return () => {
      glRendererRef.current?.destroy();
      glRendererRef.current = null;
      glAttemptedRef.current = false;
    };
  }, []);

  useEffect(() => {
    const el = rootRef.current;
    const cv = canvasRef.current;
    if (!el || !cv) return;

    if (!glAttemptedRef.current) {
      glAttemptedRef.current = true;
      glRendererRef.current = createLeafWebGLRenderer(cv);
    }

    const glRenderer = glRendererRef.current;
    const ctx2d = glRenderer ? null : cv.getContext("2d");
    if (!glRenderer && !ctx2d) return;

    const [sunX, sunY] = sunVector(angle);
    const canopy = glRenderer ? null : createCanopy(dVal, seed);

    let W = 1;
    let H = 1;
    let dpr = 1;
    let dark = isDarkScope(el);
    let palette = resolvePalette(variant, dark);

    // Canvas 2D fallback buffers
    let sw = 128;
    let sh = 96;
    let pad = 24;
    let plateW = 1;
    let plateH = 1;
    let litCanvas = makeCanvas(1, 1);
    let shadeCanvas = makeCanvas(1, 1);
    let workCanvas = makeCanvas(1, 1);
    let shadowCanvas = makeCanvas(1, 1);
    let organicMaskCanvas: HTMLCanvasElement | null = null;

    const resolveCustomRgb = (css: string | undefined): Rgb | null => {
      if (!css || !css.trim()) return null;
      const [r, g, b] = resolveRgba(el, css.trim());
      return [r, g, b];
    };

    const recolor = () => {
      dark = isDarkScope(el);
      palette = resolvePalette(variant, dark, resolveCustomRgb(lightColor), resolveCustomRgb(shadowColor));
    };

    const bakePlates2D = () => {
      if (glRenderer) return;
      const maxPlate = 1280;
      const k = Math.min(1, maxPlate / Math.max(W, H, 1));
      plateW = Math.max(1, Math.round(W * k));
      plateH = Math.max(1, Math.round(H * k));

      litCanvas = makeCanvas(plateW, plateH);
      shadeCanvas = makeCanvas(plateW, plateH);
      workCanvas = makeCanvas(plateW, plateH);

      const litCtx = litCanvas.getContext("2d");
      const shadeCtx = shadeCanvas.getContext("2d");
      if (litCtx) bakeSurfacePlate2D(litCtx, plateW, plateH, variant, palette, "lit", seed);
      if (shadeCtx) bakeSurfacePlate2D(shadeCtx, plateW, plateH, variant, palette, "shade", seed);
      organicMaskCanvas = edge === "organic" ? bakeOrganicMask2D(plateW, plateH, variant, seed) : null;
    };

    const resize = () => {
      const fit = fitCanvas(cv, el, 2);
      W = fit.W;
      H = fit.H;
      dpr = fit.dpr;
      if (!glRenderer) {
        const buf = shadowBufferSize(fit.w, fit.h, 280);
        sw = buf.sw;
        sh = buf.sh;
        pad = buf.pad;
        shadowCanvas = makeCanvas(sw + pad * 2, sh + pad * 2);
        bakePlates2D();
      }
    };

    const drawShadowMask2D = (t: number) => {
      if (!canopy) return;
      const sctx = shadowCanvas.getContext("2d");
      if (!sctx) return;
      const bw = shadowCanvas.width;
      const bh = shadowCanvas.height;
      sctx.setTransform(1, 0, 0, 1, 0, 0);
      sctx.filter = "none";
      sctx.clearRect(0, 0, bw, bh);

      const shortAxis = Math.min(sw, sh);
      const shadowScale = Math.max(0.75, Math.min(1.4, Math.max(sw, sh) / 260));
      const ptr = pointerRef.current;
      const activeGusts = gustsRef.current;

      const sunShiftX = -sunX * 0.055;
      const sunShiftY = -sunY * 0.055;

      for (const depth of [2, 1, 0] as const) {
        const blurPx = penumbraBlurPx(sVal, depth, shadowScale);
        try {
          sctx.filter = `blur(${blurPx.toFixed(1)}px)`;
        } catch {
          sctx.filter = "none";
        }

        for (let bi = 0; bi < canopy.boughs.length; bi++) {
          const b = canopy.boughs[bi]!;
          if (b.depth !== depth) continue;

          const [sdx, sdy, sRot] = boughSway(t, wVal, b.phase, b.freq, b.amp, b.rotAmp, sunX, sunY);
          const ax = pad + (b.ax + sunShiftX + sdx) * sw;
          const ay = pad + (b.ay + sunShiftY + sdy) * sh;

          const twigEndX = ax + (b.twigDx * Math.cos(sRot) - b.twigDy * Math.sin(sRot)) * sw;
          const twigEndY = ay + (b.twigDx * Math.sin(sRot) + b.twigDy * Math.cos(sRot)) * sh;
          sctx.strokeStyle = `rgb(0 0 0 / ${(depth === 0 ? 0.48 : 0.32).toFixed(2)})`;
          sctx.lineWidth = Math.max(1.2, shortAxis * (depth === 0 ? 0.015 : 0.01));
          sctx.lineCap = "round";
          sctx.beginPath();
          sctx.moveTo(ax, ay);
          sctx.lineTo(twigEndX, twigEndY);
          sctx.stroke();

          const cosR = Math.cos(sRot);
          const sinR = Math.sin(sRot);

          for (let li = 0; li < b.leaves.length; li++) {
            const leaf = b.leaves[li]!;
            const rox = leaf.ox * cosR - leaf.oy * sinR;
            const roy = leaf.ox * sinR + leaf.oy * cosR;
            const normX = b.ax + sunShiftX + sdx + rox;
            const normY = b.ay + sunShiftY + sdy + roy;

            let gdx = 0;
            let gdy = 0;
            let gRot = 0;
            if (interactive && !reduced && !paused) {
              const pg = pointerGust(normX, normY, ptr);
              gdx += pg[0];
              gdy += pg[1];
              gRot += pg[2];
              for (let gi = 0; gi < activeGusts.length; gi++) {
                const cg = clickGustForce(normX, normY, activeGusts[gi]!, t);
                gdx += cg[0];
                gdy += cg[1];
                gRot += cg[2];
              }
            }
            const flutter = leafFlutter(t, wVal, leaf.flutterPhase, leaf.flutterFreq, leaf.reach);

            const lx = pad + (normX + gdx) * sw;
            const ly = pad + (normY + gdy) * sh;
            const lenPx = leaf.len * shortAxis * 1.22;
            const widPx = lenPx * leaf.aspect;

            sctx.fillStyle = `rgb(0 0 0 / ${leaf.alpha.toFixed(3)})`;
            drawLeafSilhouette(sctx, lx, ly, lenPx, widPx, leaf.rot + sRot + flutter + gRot, leaf.curve);
          }
        }
      }

      sctx.filter = "none";
    };

    const draw2D = (t: number) => {
      if (!ctx2d || !W || !H) return;
      drawShadowMask2D(t);

      const wctx = workCanvas.getContext("2d");
      if (wctx) {
        wctx.setTransform(1, 0, 0, 1, 0, 0);
        wctx.globalCompositeOperation = "source-over";
        wctx.globalAlpha = 1;
        wctx.clearRect(0, 0, plateW, plateH);
        wctx.drawImage(shadowCanvas, pad, pad, sw, sh, 0, 0, plateW, plateH);
        wctx.globalCompositeOperation = "source-in";
        wctx.drawImage(shadeCanvas, 0, 0, plateW, plateH);
        wctx.globalCompositeOperation = "source-over";
      }

      ctx2d.setTransform(1, 0, 0, 1, 0, 0);
      ctx2d.globalCompositeOperation = "source-over";
      ctx2d.globalAlpha = 1;
      ctx2d.clearRect(0, 0, W, H);
      ctx2d.drawImage(litCanvas, 0, 0, W, H);

      ctx2d.globalAlpha = palette.shadowAlpha;
      ctx2d.drawImage(workCanvas, 0, 0, W, H);

      if (palette.bloomAlpha > 0.005) {
        const bloomX = (0.5 + sunX * 0.32 + Math.sin(t * 0.35 * wVal) * 0.025) * W;
        const bloomY = (0.5 - sunY * 0.32 + Math.cos(t * 0.28 * wVal) * 0.02) * H;
        const radius = Math.max(W, H) * 0.65;
        const bg = ctx2d.createRadialGradient(bloomX, bloomY, 0, bloomX, bloomY, radius);
        bg.addColorStop(0, rgbCss(palette.bloom, palette.bloomAlpha));
        bg.addColorStop(0.55, rgbCss(palette.bloom, palette.bloomAlpha * 0.35));
        bg.addColorStop(1, rgbCss(palette.bloom, 0));
        ctx2d.globalCompositeOperation = "screen";
        ctx2d.globalAlpha = 1;
        ctx2d.fillStyle = bg;
        ctx2d.fillRect(0, 0, W, H);
        ctx2d.globalCompositeOperation = "source-over";
      }

      if (edge === "organic" && organicMaskCanvas) {
        ctx2d.globalCompositeOperation = "destination-in";
        ctx2d.globalAlpha = 1;
        ctx2d.drawImage(organicMaskCanvas, 0, 0, W, H);
        ctx2d.globalCompositeOperation = "source-over";
      }
    };

    const draw = (t: number) => {
      if (!W || !H) return;
      if (glRenderer) {
        const p = pointerRef.current;
        const active = gustsRef.current;
        const ripTuple = (idx: number): [number, number, number, number] => {
          const g = active[idx];
          if (!g) return [0, 0, 99, 0];
          const age = t - g.startTime;
          if (age < 0 || age > 2.6) return [0, 0, 99, 0];
          return [g.x, g.y, age, g.strength];
        };

        glRenderer.render({
          width: W,
          height: H,
          dpr,
          time: t,
          wind: wVal,
          density: dVal,
          softness: sVal,
          angle,
          sunX,
          sunY,
          seed,
          variant,
          edge,
          dark,
          pointerX: p.x,
          pointerY: p.y,
          pointerEnergy: interactive && !reduced && !paused ? p.energy : 0,
          pointerVx: p.vx,
          pointerVy: p.vy,
          ripples: [ripTuple(0), ripTuple(1), ripTuple(2)],
          palette,
        });
      } else {
        draw2D(t);
      }
    };

    recolor();
    resize();
    // Render one composed dappled frame immediately (also serves paused, wind=0 & reduced-motion states)
    draw(clockRef.current);

    const ro = new ResizeObserver(() => {
      resize();
      draw(clockRef.current);
    });
    ro.observe(el);

    const unTheme = watchTheme(() => {
      recolor();
      bakePlates2D();
      draw(clockRef.current);
    });

    const onContextLost = (e: Event) => {
      e.preventDefault();
    };
    const onContextRestored = () => {
      glRendererRef.current?.destroy();
      glRendererRef.current = createLeafWebGLRenderer(cv);
      draw(clockRef.current);
    };
    cv.addEventListener("webglcontextlost", onContextLost);
    cv.addEventListener("webglcontextrestored", onContextRestored);

    const onPointerMove = (e: PointerEvent) => {
      if (!interactive || !live || reduced || paused) return;
      if (e.pointerType === "touch") return;
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      const nx = (e.clientX - r.left) / r.width;
      const ny = (e.clientY - r.top) / r.height;
      const inside = nx >= -0.05 && nx <= 1.05 && ny >= -0.05 && ny <= 1.05;
      targetPointerRef.current = { x: nx, y: ny, active: inside };
    };

    const onPointerDown = (e: PointerEvent) => {
      if (!interactive || !live || reduced || paused) return;
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      const nx = (e.clientX - r.left) / r.width;
      const ny = (e.clientY - r.top) / r.height;
      if (nx < 0 || nx > 1 || ny < 0 || ny > 1) return;
      const list = gustsRef.current.filter((g) => clockRef.current - g.startTime < 2.6);
      list.push({ x: nx, y: ny, startTime: clockRef.current, strength: 1 });
      if (list.length > 3) list.shift();
      gustsRef.current = list;
    };

    const onPointerLeave = () => {
      targetPointerRef.current.active = false;
    };

    document.addEventListener("pointermove", onPointerMove, { passive: true });
    document.addEventListener("pointerdown", onPointerDown, { passive: true });
    el.addEventListener("pointerleave", onPointerLeave, { passive: true });

    const shouldAnimate = live && !reduced && !paused && wVal > 0;
    let raf = 0;
    let last = performance.now();

    const tick = (now: number) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000));
      last = now;
      clockRef.current += dt;

      // Smoothly ease pointer breeze state
      const p = pointerRef.current;
      const target = targetPointerRef.current;
      const ease = 1 - Math.exp(-dt * 7.5);
      const prevX = p.x;
      const prevY = p.y;
      p.x += (target.x - p.x) * ease;
      p.y += (target.y - p.y) * ease;
      p.vx = (p.x - prevX) / dt;
      p.vy = (p.y - prevY) / dt;
      const targetEnergy = target.active && interactive ? 1 : 0;
      p.energy += (targetEnergy - p.energy) * (1 - Math.exp(-dt * (targetEnergy ? 6 : 3.2)));

      // Prune expired click gusts
      if (gustsRef.current.length > 0) {
        gustsRef.current = gustsRef.current.filter((g) => clockRef.current - g.startTime < 2.6);
      }

      draw(clockRef.current);
      raf = requestAnimationFrame(tick);
    };

    if (shouldAnimate) {
      raf = requestAnimationFrame(tick);
    }

    return () => {
      cancelAnimationFrame(raf);
      cv.removeEventListener("webglcontextlost", onContextLost);
      cv.removeEventListener("webglcontextrestored", onContextRestored);
      document.removeEventListener("pointermove", onPointerMove);
      document.removeEventListener("pointerdown", onPointerDown);
      el.removeEventListener("pointerleave", onPointerLeave);
      ro.disconnect();
      unTheme();
    };
  }, [variant, edge, wVal, dVal, sVal, angle, interactive, paused, lightColor, shadowColor, seed, live, reduced]);

  return (
    <BackgroundFrame
      ref={rootRef}
      name="leaf-shadow"
      live={live && !paused && wVal > 0}
      mask={mask}
      focus={focus}
      className={className}
      style={style}
      layer={<canvas ref={canvasRef} className="absolute inset-0" />}
    >
      {children}
    </BackgroundFrame>
  );
}
