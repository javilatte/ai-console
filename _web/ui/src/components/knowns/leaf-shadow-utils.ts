// From Knowns UI (https://ui.knowns.dev/r/leaf-shadow.json, MIT, Copyright (c) 2026 Knowns Lab; LICENSES/knowns-ui-MIT.txt), copied on 2026-12-19 and reviewed. Change it here as our own code.
/** @registry part-of="leaf-shadow" */
import { mulberry32 } from "./bg-utils";

/** Visual surface styles for LeafShadow. */
export type LeafShadowVariant = "grass" | "crayon" | "pastel" | "meadow" | "paper";

export const LEAF_SHADOW_VARIANTS: readonly LeafShadowVariant[] = ["grass", "crayon", "pastel", "meadow", "paper"] as const;

/** Edge framing style for LeafShadow. */
export type LeafShadowEdge = "bleed" | "organic";

export const LEAF_SHADOW_EDGES: readonly LeafShadowEdge[] = ["bleed", "organic"] as const;

export type Rgb = [number, number, number];

export interface LeafShadowPalette {
  /** Sunlit base fill. */
  litBase: Rgb;
  /** Bright sunlit highlight tone (blade tips, paper tooth, golden haze). */
  litHigh: Rgb;
  /** Secondary sunlit warm midtone. */
  litMid: Rgb;
  /** Shaded canopy base fill. */
  shadeBase: Rgb;
  /** Deepest umbra shadow tone. */
  shadeDeep: Rgb;
  /** Soft penumbra mid-shadow tone. */
  shadeMid: Rgb;
  /** Warm sunlight / cool moonlight rim glow applied in bright pockets. */
  bloom: Rgb;
  /** Bloom opacity (0..0.35). */
  bloomAlpha: number;
  /** Overall opacity of the canopy shadow composite (0..1). */
  shadowAlpha: number;
}

export interface LeafDescriptor {
  /** Offset from bough anchor in normalized field units. */
  ox: number;
  oy: number;
  /** Leaf length as a fraction of the field's shorter axis. */
  len: number;
  /** Leaf width-to-length ratio. */
  aspect: number;
  /** Base leaf orientation in radians. */
  rot: number;
  /** Subtle asymmetric stem curve (-1..1). */
  curve: number;
  /** Individual leaf opacity (0.35..1). */
  alpha: number;
  /** Secondary flutter phase. */
  flutterPhase: number;
  /** Secondary flutter frequency multiplier. */
  flutterFreq: number;
  /** How far along the bough (0..1); tips sway more than bases. */
  reach: number;
}

export interface CanopyBough {
  /** Anchor point in normalized [0..1] space (may extend past edges). */
  ax: number;
  ay: number;
  /** Depth stratum: 0 = near crisp foliage, 1 = mid canopy, 2 = distant soft bough. */
  depth: 0 | 1 | 2;
  /** Primary sway phase. */
  phase: number;
  /** Primary sway speed multiplier. */
  freq: number;
  /** Sway amplitude in normalized units. */
  amp: number;
  /** Angular sway amplitude in radians. */
  rotAmp: number;
  /** Twig control vectors for subtle branch silhouettes connecting leaf clusters. */
  twigDx: number;
  twigDy: number;
  /** Leaves attached to this bough. */
  leaves: LeafDescriptor[];
}

export interface CanopyModel {
  boughs: CanopyBough[];
  leafCount: number;
}

export interface PointerState {
  /** Normalized x, y in 0..1. */
  x: number;
  y: number;
  /** Smoothed active gust intensity 0..1. */
  energy: number;
  /** Smoothed directional gust velocity. */
  vx: number;
  vy: number;
}

export interface ClickGust {
  /** Origin in normalized [0..1] space. */
  x: number;
  y: number;
  /** Clock timestamp (seconds) when triggered. */
  startTime: number;
  /** Peak impulse strength (0..1). */
  strength: number;
}

/** Clamp helper. */
export function clamp(v: number, lo: number, hi: number): number {
  if (!Number.isFinite(v)) return lo;
  return v < lo ? lo : v > hi ? hi : v;
}

export function clampWind(wind = 1): number {
  return clamp(wind, 0, 2);
}

export function clampDensity(density = 0.58): number {
  return clamp(density, 0.2, 1);
}

export function clampSoftness(softness = 0.55): number {
  return clamp(softness, 0, 1);
}

/** Stable integer variant index for shader uniforms. */
export function variantIndex(variant: LeafShadowVariant): number {
  switch (variant) {
    case "grass":
      return 0;
    case "crayon":
      return 1;
    case "pastel":
      return 2;
    case "meadow":
      return 3;
    case "paper":
      return 4;
  }
}

/** Stable integer edge index for shader uniforms. */
export function edgeIndex(edge: LeafShadowEdge): number {
  return edge === "organic" ? 1 : 0;
}

/** Convert 0..255 sRGB triplet into 0..1 normalized vec3 for WebGL uniforms. */
export function rgbToVec3(c: Rgb): [number, number, number] {
  return [c[0] / 255, c[1] / 255, c[2] / 255];
}

/** Mix two sRGB triplets by t in [0, 1]. */
export function mixRgb(a: Rgb, b: Rgb, t: number): Rgb {
  const u = clamp(t, 0, 1);
  return [
    Math.round(a[0] + (b[0] - a[0]) * u),
    Math.round(a[1] + (b[1] - a[1]) * u),
    Math.round(a[2] + (b[2] - a[2]) * u),
  ];
}

/** Format RGB with optional alpha for Canvas 2D fillStyle/strokeStyle. */
export function rgbCss(c: Rgb, alpha = 1): string {
  if (alpha >= 0.999) return `rgb(${c[0]} ${c[1]} ${c[2]})`;
  return `rgb(${c[0]} ${c[1]} ${c[2]} / ${clamp(alpha, 0, 1).toFixed(3)})`;
}

/**
 * Art-directed high-contrast botanical palettes for all 5 tactile surfaces across Light and Dark modes.
 * Calibrated for unmistakable sunlight-vs-canopy-shade contrast (never murky uniform grey fog).
 */
const LIGHT_PALETTES: Record<LeafShadowVariant, LeafShadowPalette> = {
  grass: {
    litBase: [236, 242, 178],
    litHigh: [248, 251, 208],
    litMid: [154, 204, 148],
    shadeBase: [76, 132, 96],
    shadeDeep: [44, 92, 62],
    shadeMid: [116, 168, 122],
    bloom: [248, 252, 208],
    bloomAlpha: 0.16,
    shadowAlpha: 0.98,
  },
  crayon: {
    litBase: [247, 230, 108],
    litHigh: [252, 243, 158],
    litMid: [94, 178, 72],
    shadeBase: [18, 102, 56],
    shadeDeep: [10, 66, 36],
    shadeMid: [56, 144, 68],
    bloom: [255, 244, 170],
    bloomAlpha: 0.12,
    shadowAlpha: 0.96,
  },
  pastel: {
    litBase: [245, 242, 194],
    litHigh: [252, 249, 218],
    litMid: [168, 212, 168],
    shadeBase: [92, 142, 120],
    shadeDeep: [56, 98, 82],
    shadeMid: [130, 178, 148],
    bloom: [252, 248, 214],
    bloomAlpha: 0.14,
    shadowAlpha: 0.94,
  },
  meadow: {
    litBase: [204, 217, 132],
    litHigh: [236, 244, 172],
    litMid: [52, 118, 41],
    shadeBase: [10, 42, 16],
    shadeDeep: [5, 24, 10],
    shadeMid: [34, 86, 32],
    bloom: [232, 242, 162],
    bloomAlpha: 0.18,
    shadowAlpha: 0.98,
  },
  paper: {
    litBase: [250, 247, 239],
    litHigh: [255, 253, 248],
    litMid: [238, 234, 220],
    shadeBase: [154, 156, 142],
    shadeDeep: [108, 112, 100],
    shadeMid: [192, 191, 178],
    bloom: [255, 248, 224],
    bloomAlpha: 0.16,
    shadowAlpha: 0.94,
  },
};

const DARK_PALETTES: Record<LeafShadowVariant, LeafShadowPalette> = {
  grass: {
    litBase: [142, 194, 134],
    litHigh: [188, 228, 168],
    litMid: [66, 114, 78],
    shadeBase: [16, 40, 26],
    shadeDeep: [7, 22, 14],
    shadeMid: [36, 74, 50],
    bloom: [184, 230, 172],
    bloomAlpha: 0.14,
    shadowAlpha: 0.98,
  },
  crayon: {
    litBase: [212, 196, 98],
    litHigh: [236, 222, 138],
    litMid: [72, 136, 62],
    shadeBase: [14, 52, 32],
    shadeDeep: [8, 30, 18],
    shadeMid: [42, 92, 48],
    bloom: [224, 212, 136],
    bloomAlpha: 0.12,
    shadowAlpha: 0.96,
  },
  pastel: {
    litBase: [146, 182, 178],
    litHigh: [188, 218, 212],
    litMid: [78, 118, 118],
    shadeBase: [20, 34, 40],
    shadeDeep: [10, 18, 24],
    shadeMid: [48, 76, 82],
    bloom: [188, 220, 222],
    bloomAlpha: 0.12,
    shadowAlpha: 0.96,
  },
  meadow: {
    litBase: [164, 186, 104],
    litHigh: [212, 226, 144],
    litMid: [44, 96, 42],
    shadeBase: [8, 26, 14],
    shadeDeep: [4, 14, 8],
    shadeMid: [26, 62, 28],
    bloom: [218, 226, 148],
    bloomAlpha: 0.16,
    shadowAlpha: 0.98,
  },
  paper: {
    litBase: [64, 78, 98],
    litHigh: [94, 112, 138],
    litMid: [44, 54, 70],
    shadeBase: [14, 18, 26],
    shadeDeep: [7, 10, 15],
    shadeMid: [28, 36, 48],
    bloom: [176, 204, 240],
    bloomAlpha: 0.14,
    shadowAlpha: 0.96,
  },
};

/** Resolve the full palette for a variant + theme, incorporating optional user light/shadow color overrides. */
export function resolvePalette(
  variant: LeafShadowVariant,
  dark: boolean,
  lightOverride?: Rgb | null,
  shadowOverride?: Rgb | null,
): LeafShadowPalette {
  const base = dark ? DARK_PALETTES[variant] : LIGHT_PALETTES[variant];
  let litBase = base.litBase;
  let litHigh = base.litHigh;
  let litMid = base.litMid;
  let shadeBase = base.shadeBase;
  let shadeDeep = base.shadeDeep;
  let shadeMid = base.shadeMid;
  let bloom = base.bloom;

  if (lightOverride) {
    litBase = lightOverride;
    litHigh = mixRgb(lightOverride, [255, 255, 244], dark ? 0.24 : 0.34);
    litMid = mixRgb(lightOverride, shadeBase, 0.2);
    bloom = mixRgb(lightOverride, [255, 248, 218], 0.45);
  }
  if (shadowOverride) {
    shadeBase = shadowOverride;
    shadeDeep = mixRgb(shadowOverride, [0, 0, 0], dark ? 0.46 : 0.38);
    shadeMid = mixRgb(shadowOverride, litBase, 0.3);
  }
  return {
    litBase,
    litHigh,
    litMid,
    shadeBase,
    shadeDeep,
    shadeMid,
    bloom,
    bloomAlpha: base.bloomAlpha,
    shadowAlpha: base.shadowAlpha,
  };
}

/** Convert sunlight angle in degrees to a unit direction vector [dx, dy]. */
export function sunVector(angleDeg = -35): [number, number] {
  const rad = ((Number.isFinite(angleDeg) ? angleDeg : -35) * Math.PI) / 180;
  return [Math.cos(rad), Math.sin(rad)];
}

/** Compute compact, aspect-locked offscreen shadow buffer dimensions (capped for 60fps Canvas 2D fallback). */
export function shadowBufferSize(w: number, h: number, maxDim = 280): { sw: number; sh: number; pad: number } {
  const cw = Math.max(1, w);
  const ch = Math.max(1, h);
  const scale = Math.min(1, maxDim / Math.max(cw, ch));
  const sw = Math.max(48, Math.round(cw * scale));
  const sh = Math.max(48, Math.round(ch * scale));
  return { sw, sh, pad: 24 };
}

/**
 * Generates a deterministic, art-directed botanical canopy of layered boughs and smaller clustered leaves
 * for the Canvas 2D fallback renderer. Composed with a lush upper-right crown, sweeping diagonal
 * central boughs, and open sunlit clearings on the lower-left and bottom-right (no circular blobs).
 */
export function createCanopy(density = 0.58, seed = 13): CanopyModel {
  const d = clampDensity(density);
  const rng = mulberry32(seed);
  const boughs: CanopyBough[] = [];

  const anchors: Array<{ ax: number; ay: number; depth: 0 | 1 | 2; dirX: number; dirY: number; scale: number; minDensity: number }> = [
    // Primary upper-right lush overhang
    { ax: 0.96, ay: 0.04, depth: 1, dirX: -0.44, dirY: 0.30, scale: 1.12, minDensity: 0.2 },
    { ax: 0.80, ay: -0.02, depth: 0, dirX: -0.34, dirY: 0.36, scale: 1.08, minDensity: 0.2 },
    { ax: 0.98, ay: 0.24, depth: 0, dirX: -0.42, dirY: 0.22, scale: 1.04, minDensity: 0.2 },
    { ax: 0.58, ay: 0.02, depth: 2, dirX: -0.28, dirY: 0.36, scale: 1.02, minDensity: 0.2 },
    // Mid-canopy diagonal dappled branches crossing center-right
    { ax: 0.90, ay: 0.46, depth: 0, dirX: -0.42, dirY: 0.20, scale: 0.96, minDensity: 0.22 },
    { ax: 0.70, ay: 0.26, depth: 1, dirX: -0.32, dirY: 0.36, scale: 0.96, minDensity: 0.24 },
    { ax: 0.58, ay: 0.46, depth: 0, dirX: -0.26, dirY: 0.30, scale: 0.90, minDensity: 0.28 },
    // Delicate upper-left framing sprig
    { ax: 0.16, ay: 0.04, depth: 2, dirX: 0.24, dirY: 0.26, scale: 0.84, minDensity: 0.24 },
    // Lower-center dappled reach (keeps bottom-right corner airy)
    { ax: 0.70, ay: 0.70, depth: 1, dirX: -0.28, dirY: 0.22, scale: 0.88, minDensity: 0.34 },
    { ax: 0.42, ay: 0.30, depth: 1, dirX: -0.22, dirY: 0.24, scale: 0.84, minDensity: 0.42 },
    // Higher-density extra boughs for fuller canopy coverage
    { ax: 0.34, ay: 0.52, depth: 2, dirX: -0.22, dirY: 0.24, scale: 0.82, minDensity: 0.52 },
    { ax: 0.06, ay: 0.34, depth: 2, dirX: 0.24, dirY: 0.18, scale: 0.78, minDensity: 0.62 },
    { ax: 0.86, ay: 0.76, depth: 2, dirX: -0.26, dirY: 0.14, scale: 0.80, minDensity: 0.72 },
    { ax: 0.48, ay: 0.78, depth: 2, dirX: -0.22, dirY: 0.16, scale: 0.78, minDensity: 0.80 },
  ];

  let leafCount = 0;

  for (let bi = 0; bi < anchors.length; bi++) {
    const a = anchors[bi]!;
    if (d < a.minDensity - 0.04) continue;

    const depthFactor = a.depth === 0 ? 0.94 : a.depth === 1 ? 0.78 : 0.58;
    const jitterX = (rng() - 0.5) * 0.04;
    const jitterY = (rng() - 0.5) * 0.04;
    const twigDx = a.dirX * (0.88 + rng() * 0.26);
    const twigDy = a.dirY * (0.88 + rng() * 0.26);
    const baseAngle = Math.atan2(twigDy, twigDx);

    const leaves: LeafDescriptor[] = [];
    const subTwigs = Math.max(3, Math.round((3.4 + d * 2.2) * a.scale));

    for (let ti = 0; ti < subTwigs; ti++) {
      const reach = 0.18 + ((ti + 0.2 + rng() * 0.55) / subTwigs) * 0.78;
      const side = ti % 2 === 0 ? 1 : -1;
      const forkAng = baseAngle + side * (0.48 + rng() * 0.45);
      const subLen = (0.09 + rng() * 0.10) * a.scale * (1.05 - reach * 0.28);
      const sx = twigDx * reach;
      const sy = twigDy * reach;

      // Alternating leaves + terminal rosette on each secondary twig
      const clusterSize = Math.max(4, Math.round((4.5 + d * 3.5) * a.scale));
      for (let li = 0; li < clusterSize; li++) {
        const isTerminal = li >= clusterSize - 3;
        const u = isTerminal ? 0.88 + rng() * 0.14 : 0.22 + (li / Math.max(1, clusterSize - 3)) * 0.62;
        const lSide = li % 2 === 0 ? 1 : -1;
        const ox = sx + Math.cos(forkAng) * subLen * u + (rng() - 0.5) * 0.018;
        const oy = sy + Math.sin(forkAng) * subLen * u + (rng() - 0.5) * 0.018;
        const len = (0.044 + rng() * 0.038) * a.scale * (isTerminal ? 0.88 : 1.0);
        const aspect = 0.28 + rng() * 0.22;
        const rot = isTerminal
          ? forkAng + ((li - (clusterSize - 2)) * 0.55) + (rng() - 0.5) * 0.28
          : forkAng + lSide * (0.42 + rng() * 0.58) + (rng() - 0.5) * 0.24;

        leaves.push({
          ox,
          oy,
          len,
          aspect,
          rot,
          curve: (rng() - 0.5) * 0.46,
          alpha: (0.62 + rng() * 0.34) * depthFactor,
          flutterPhase: rng() * Math.PI * 2,
          flutterFreq: 0.9 + rng() * 0.65,
          reach: Math.min(1, reach + u * 0.25),
        });
      }
    }

    leafCount += leaves.length;
    boughs.push({
      ax: a.ax + jitterX,
      ay: a.ay + jitterY,
      depth: a.depth,
      phase: rng() * Math.PI * 2,
      freq: 0.74 + rng() * 0.45,
      amp: (0.016 + rng() * 0.014) * (a.depth === 0 ? 1.12 : a.depth === 1 ? 0.92 : 0.68),
      rotAmp: (0.04 + rng() * 0.03) * (a.depth === 0 ? 1.1 : 0.82),
      twigDx,
      twigDy,
      leaves,
    });
  }

  return { boughs, leafCount };
}

/** Multi-frequency primary breeze sway for a bough: returns [dx, dy, dRot]. */
export function boughSway(
  t: number,
  wind: number,
  phase: number,
  freq: number,
  amp: number,
  rotAmp: number,
  sunX: number,
  sunY: number,
): [number, number, number] {
  const w = clampWind(wind);
  if (w === 0) return [0, 0, 0];
  const ampScale = 0.35 + w * 0.65;
  const speed = 0.55 + w * 0.55;
  const primary = Math.sin(t * 0.56 * speed * freq + phase);
  const gust = Math.sin(t * 0.29 * speed * freq + phase * 1.73 + 0.9);
  const cross = Math.cos(t * 0.41 * speed * freq + phase * 1.31);
  const wave = primary * 0.68 + gust * 0.32;
  const dx = (wave * sunX - cross * 0.35 * sunY) * amp * ampScale;
  const dy = (wave * sunY + cross * 0.35 * sunX) * amp * ampScale;
  const dRot = (primary * 0.65 + gust * 0.35) * rotAmp * ampScale;
  return [dx, dy, dRot];
}

/** Faster secondary leaf flutter offset in radians. */
export function leafFlutter(t: number, wind: number, phase: number, freq: number, reach: number): number {
  const w = clampWind(wind);
  if (w === 0) return 0;
  const speed = 0.7 + w * 0.65;
  const tipGain = 0.45 + reach * 0.85;
  const f1 = Math.sin(t * 1.55 * speed * freq + phase);
  const f2 = Math.sin(t * 2.45 * speed * freq + phase * 1.41);
  return (f1 * 0.65 + f2 * 0.35) * 0.085 * (0.4 + w * 0.6) * tipGain;
}

/**
 * Radial pointer breeze gust: gently parts leaves near the pointer so dappled light opens
 * slightly as the cursor glides across the canopy. Returns [dx, dy, dRot].
 */
export function pointerGust(
  lx: number,
  ly: number,
  pointer: PointerState,
  radius = 0.32,
): [number, number, number] {
  if (pointer.energy <= 0.002) return [0, 0, 0];
  const dx = lx - pointer.x;
  const dy = ly - pointer.y;
  const distSq = dx * dx + dy * dy;
  const rSq = radius * radius;
  if (distSq >= rSq) return [0, 0, 0];
  const dist = Math.sqrt(distSq);
  const u = 1 - dist / radius;
  const falloff = u * u * (3 - 2 * u) * pointer.energy;
  const nx = dist > 1e-4 ? dx / dist : 0;
  const ny = dist > 1e-4 ? dy / dist : 0;
  const push = 0.048 * falloff;
  return [
    nx * push + pointer.vx * 0.025 * falloff,
    ny * push + pointer.vy * 0.025 * falloff,
    (nx * 0.14 - ny * 0.08) * falloff,
  ];
}

/**
 * Expanding click gust wave: returns radial [dx, dy, dRot] impulse for a point at (lx, ly)
 * given an active click gust at current clock `t`. Decays cleanly to [0, 0, 0] after ~2.6s.
 */
export function clickGustForce(lx: number, ly: number, gust: ClickGust, t: number): [number, number, number] {
  const age = t - gust.startTime;
  if (age < 0 || age > 2.6 || gust.strength <= 0.002) return [0, 0, 0];
  const dx = lx - gust.x;
  const dy = ly - gust.y;
  const dist = Math.hypot(dx, dy);
  const ringR = 0.03 + age * 0.42;
  const ringW = 0.08 + age * 0.07;
  const diff = (dist - ringR) / ringW;
  const env = Math.exp(-diff * diff) * gust.strength * Math.exp(-age * 1.15) * clamp(age / 0.08, 0, 1);
  if (env <= 0.001) return [0, 0, 0];
  const nx = dist > 1e-4 ? dx / dist : 0;
  const ny = dist > 1e-4 ? dy / dist : 0;
  const push = 0.052 * env;
  return [nx * push, ny * push, (nx * 0.16 - ny * 0.1) * env];
}

/** Compute penumbra blur radius in shadow-canvas px for a given softness (0..1) and depth stratum. */
export function penumbraBlurPx(softness: number, depth: 0 | 1 | 2, shadowScale: number): number {
  const s = clampSoftness(softness);
  const depthBias = depth === 0 ? 0.65 : depth === 1 ? 0.98 : 1.38;
  return Math.max(0.7, (1.1 + s * 8.2) * depthBias * shadowScale);
}
