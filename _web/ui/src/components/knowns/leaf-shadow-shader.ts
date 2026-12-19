// From Knowns UI (https://ui.knowns.dev/r/leaf-shadow.json, MIT, Copyright (c) 2026 Knowns Lab; LICENSES/knowns-ui-MIT.txt), copied on 2026-12-19 and reviewed. Change it here as our own code.
/** @registry part-of="leaf-shadow" */
import { mulberry32 } from "./bg-utils";
import type { LeafShadowEdge, LeafShadowPalette, LeafShadowVariant } from "./leaf-shadow-utils";
import { edgeIndex, rgbToVec3 } from "./leaf-shadow-utils";

export interface LeafShaderParams {
  width: number;
  height: number;
  dpr: number;
  time: number;
  wind: number;
  density: number;
  softness: number;
  angle: number;
  sunX: number;
  sunY: number;
  seed: number;
  variant: LeafShadowVariant;
  edge: LeafShadowEdge;
  dark: boolean;
  pointerX: number;
  pointerY: number;
  pointerEnergy: number;
  pointerVx: number;
  pointerVy: number;
  ripples: readonly [
    [number, number, number, number],
    [number, number, number, number],
    [number, number, number, number],
  ];
  palette: LeafShadowPalette;
}

interface BrushProfile {
  count: number;
  len: number;
  wid: number;
  ang: number;
  spread: number;
  curve: number;
  bend: number;
  alpha: number;
  soft: number;
  tooth: number;
  steps: number;
}

const MAX_STROKES = 165000;
const SEGS = 6;
const SIM_DT = 1 / 120;

const BRUSHES: Record<Exclude<LeafShadowVariant, "paper">, BrushProfile> = {
  grass: {
    count: 165000,
    len: 0.060,
    wid: 0.0017,
    ang: 0.12,
    spread: 0.56,
    curve: 0.22,
    bend: 0.022,
    alpha: 0.82,
    soft: 0.58,
    tooth: 0.22,
    steps: 0,
  },
  crayon: {
    count: 28000,
    len: 0.112,
    wid: 0.0084,
    ang: 0.82,
    spread: 0.38,
    curve: 0.1,
    bend: 0.01,
    alpha: 0.92,
    soft: 0.24,
    tooth: 0.96,
    steps: 4,
  },
  pastel: {
    count: 42000,
    len: 0.075,
    wid: 0.0112,
    ang: 1.32,
    spread: 0.58,
    curve: 0.24,
    bend: 0.012,
    alpha: 0.44,
    soft: 0.88,
    tooth: 0.54,
    steps: 0,
  },
  meadow: {
    count: 165000,
    len: 0.060,
    wid: 0.0017,
    ang: 0.1,
    spread: 0.56,
    curve: 0.22,
    bend: 0.022,
    alpha: 0.86,
    soft: 0.58,
    tooth: 0.14,
    steps: 0,
  },
};

/* Shared GLSL ES 3.00 wind field, gusts, and interactive pointer/click wave helpers. */
const GLSL_WIND = `
float h21(vec2 p) {
  vec2 k = fract(p * vec2(0.1031, 0.11369));
  k += dot(k, k.yx + 33.33);
  return fract((k.x + k.y) * k.x);
}

float vnoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(h21(i), h21(i + vec2(1.0, 0.0)), u.x),
    mix(h21(i + vec2(0.0, 1.0)), h21(i + vec2(1.0, 1.0)), u.x),
    u.y
  );
}

vec2 vnoise2(vec2 p) {
  return vec2(vnoise(p), vnoise(p + vec2(27.3, 13.7))) - 0.5;
}


const float SHADOW_TEX_ASPECT = 768.0 / 576.0;

vec2 coverShadowUv(vec2 uv, float aspect) {
  float a = max(0.2, aspect);
  vec2 s = a < SHADOW_TEX_ASPECT
    ? vec2(a / SHADOW_TEX_ASPECT, 1.0)
    : vec2(1.0, SHADOW_TEX_ASPECT / a);
  return (uv - 0.5) * s + 0.5;
}

const vec2 BREEZE_AXIS = vec2(0.966, 0.258);

float gustEnvelope(vec2 p, float t) {
  float along = dot(p, BREEZE_AXIS);
  float across = dot(p, vec2(-BREEZE_AXIS.y, BREEZE_AXIS.x));
  float frontA = vnoise(vec2(along * 1.45 - t * 0.34, across * 0.78 + t * 0.03));
  float frontB = vnoise(vec2(along * 3.6 - t * 0.92, across * 1.9 - t * 0.05) + 19.0);
  return smoothstep(0.24, 0.84, frontA * 0.72 + frontB * 0.28);
}

vec2 evalClickWave(vec2 uv, vec4 rip, float aspect) {
  float strength = rip.w;
  float age = rip.z;
  if (strength <= 0.001 || age < 0.0 || age > 2.6) return vec2(0.0);
  vec2 delta = (uv - rip.xy) * vec2(aspect, 1.0);
  float dist = length(delta);
  float rad = 0.03 + age * 0.44;
  float wid = 0.085 + age * 0.07;
  float band = (dist - rad) / wid;
  float env = exp(-band * band) * strength * exp(-age * 1.05) * smoothstep(0.0, 0.06, age);
  vec2 dir = dist > 0.0005 ? delta / dist : vec2(0.0);
  return dir * cos(band * 2.1) * env * 1.45;
}

vec2 windVelocity(vec2 worldP, vec2 uv, float t, float windAmp, float aspect, vec4 ptr, vec2 ptrVel, vec4 r0, vec4 r1, vec4 r2) {
  float breath = 0.78 + 0.22 * sin(t * 0.16 + 1.2 * sin(t * 0.06));
  float speed = (0.16 + 0.52 * gustEnvelope(worldP, t)) * breath;
  float veer = (vnoise(worldP * 1.15 + vec2(-t * 0.15, t * 0.05) + 37.0) - 0.5) * 0.72;
  float cv = cos(veer);
  float sv = sin(veer);
  vec2 dir = vec2(BREEZE_AXIS.x * cv - BREEZE_AXIS.y * sv, BREEZE_AXIS.x * sv + BREEZE_AXIS.y * cv);
  vec2 eddy = vnoise2(worldP * 12.5 - BREEZE_AXIS * t * 2.5 + vec2(0.0, t * 0.28))
            + 0.55 * vnoise2(worldP * 27.0 - BREEZE_AXIS * t * 5.2 - vec2(t * 0.45, 0.0));
  vec2 vel = (dir + eddy * 0.48) * speed * windAmp;

  if (ptr.z > 0.002) {
    vec2 dp = (uv - ptr.xy) * vec2(aspect, 1.0);
    float dist = length(dp);
    float fall = smoothstep(0.28, 0.0, dist) * ptr.z;
    vec2 pdir = dist > 0.0005 ? dp / dist : vec2(0.0);
    vel += (pdir * 0.95 + ptrVel * 0.45) * fall;
  }

  vel += evalClickWave(uv, r0, aspect);
  vel += evalClickWave(uv, r1, aspect);
  vel += evalClickWave(uv, r2, aspect);
  return vel;
}

vec2 canopyDrift(vec2 worldP, float t, float windAmp, float aspect, float layerHeight) {
  /* layerHeight: 0.0 = near/lower crisp twigs (livelier flutter), 1.0 = high/upper boughs (slower, broader drift) */
  float gain = (0.58 + 0.42 * windAmp) * min(windAmp * 10.0, 1.0);
  if (gain <= 0.0001) return vec2(0.0);

  vec2 seedOff = mix(vec2(0.0, 0.0), vec2(17.4, 9.2), layerHeight);
  float freqScale = mix(1.0, 0.58, layerHeight);
  float ph = vnoise(worldP * mix(0.82, 0.54, layerHeight) + seedOff) * 4.4;
  float swayWave = sin(t * 0.82 * freqScale + ph)
                 + 0.46 * sin(t * 1.72 * freqScale + ph * 1.62 + layerHeight * 2.1)
                 + 0.22 * sin(t * 2.65 * freqScale + ph * 2.15);
  vec2 swayDir = mix(vec2(1.0, 0.34), vec2(0.88, 0.46), layerHeight);
  vec2 sway = swayDir * swayWave * mix(1.18, 0.74, clamp(worldP.x / max(0.2, aspect), 0.0, 1.0));

  /* Gentle local twig rustle keeps pointed leaf silhouettes crisp and coherent in motion */
  vec2 flutter = vnoise2(worldP * mix(3.1, 1.85, layerHeight) + vec2(t * 0.46, -t * 0.34) * freqScale + seedOff * 1.3)
               + 0.45 * vnoise2(worldP * mix(6.4, 3.6, layerHeight) - vec2(t * 0.72, t * 0.54) * freqScale + seedOff * 2.1);

  float gust = 0.74 + 0.26 * gustEnvelope(worldP + seedOff * 0.12, t);
  float swayAmp = mix(0.017, 0.014, layerHeight);
  float flutterAmp = mix(0.011, 0.006, layerHeight);
  return (sway * swayAmp + flutter * flutterAmp) * gust * gain;
}
`;

/* Transform-feedback spring-rod physics step for all strokes in parallel on GPU. */
const SIM_VERT = `#version 300 es
precision highp float;
layout(location = 1) in vec2 aRoot;
layout(location = 2) in vec4 aAttr;
layout(location = 3) in vec4 aState;

uniform float uTime;
uniform float uDt;
uniform float uWind;
uniform float uAspect;
uniform vec4 uPointer;
uniform vec2 uPointerVel;
uniform vec4 uRipple0;
uniform vec4 uRipple1;
uniform vec4 uRipple2;

out vec4 vNextState;
${GLSL_WIND}

void main() {
  vec2 tip = aState.xy;
  vec2 vel = aState.zw;
  vec2 worldP = vec2(aRoot.x * uAspect, aRoot.y);

  /* Shorter blades oscillate briskly; longer blades sway lazily */
  float omega = 6.28318 * mix(4.3, 2.05, aAttr.z) * (0.86 + 0.28 * aAttr.w);
  vec2 air = windVelocity(worldP, aRoot, uTime, uWind, uAspect, uPointer, uPointerVel, uRipple0, uRipple1, uRipple2);
  vec2 rel = air - vel * 0.032;

  /* Aerodynamic drag + nonlinear cantilever restoring spring + internal damping */
  vec2 acc = 155.0 * rel * length(rel)
           - omega * omega * tip * (1.0 + 1.45 * dot(tip, tip))
           - 0.24 * omega * vel;

  vel += acc * uDt;
  tip += vel * uDt;
  /* Safety clamp to keep physics rock-solid across extreme gusts or tab resumes */
  float mag = length(tip);
  if (mag > 1.8) tip *= 1.8 / mag;
  vNextState = vec4(tip, vel);
}
`;

const SIM_FRAG = `#version 300 es
precision highp float;
out vec4 fragOut;
void main() { fragOut = vec4(0.0); }
`;

/* Instanced curved stroke ribbon vertex shader (grass, crayon, pastel, meadow). */
const STROKE_VERT = `#version 300 es
precision highp float;
layout(location = 0) in vec2 aStrip;
layout(location = 1) in vec2 aRoot;
layout(location = 2) in vec4 aAttr;
layout(location = 3) in vec4 aState;

uniform sampler2D uShadowTex;
uniform float uTime;
uniform float uWind;
uniform float uAspect;
uniform float uMargin;
uniform float uHeightPx;

uniform float uLen;
uniform float uWid;
uniform float uAng;
uniform float uSpread;
uniform float uCurve;
uniform float uBend;
uniform float uSteps;

uniform vec3 uShade;
uniform vec3 uMid;
uniform vec3 uLit;

uniform vec4 uPointer;
uniform vec2 uPointerVel;
uniform vec4 uRipple0;
uniform vec4 uRipple1;
uniform vec4 uRipple2;

out vec3 vColor;
out vec3 vCoords;
${GLSL_WIND}

void main() {
  /* Tapered curved ribbon geometry planted at worldP */
  vec2 rootUv = aRoot;
  vec2 worldP = vec2(rootUv.x * uAspect, rootUv.y);

  float flowAngle = uAng + (aAttr.y - 0.5) * 2.0 * uSpread + (vnoise(worldP * 2.25 + 4.8) - 0.5) * 0.88;
  vec2 dir = vec2(sin(flowAngle), -cos(flowAngle));
  vec2 nrm = vec2(dir.y, -dir.x);

  float s = aStrip.x;
  float sc = s - 0.5;
  float bladeLen = uLen * (0.56 + 0.88 * aAttr.z);
  vec2 pos = worldP + dir * sc * bladeLen + nrm * (aAttr.w - 0.5) * 2.0 * uCurve * bladeLen * (sc * sc * 4.0);

  /* Cantilevered wind deflection with realistic arc-length foreshortening */
  vec2 lean = aState.xy;
  vec2 bent = lean * uBend * 2.35 * (0.56 + 0.88 * aAttr.z) * s * s * (3.0 - s) * 0.5;
  pos += bent - dir * 0.58 * dot(bent, bent) / max(0.001, bladeLen);

  /* Sample shadow at rootUv so each individual blade carries one coherent hue from root to tip */
  vec2 uv = rootUv;
  vec2 sampleWorldP = worldP;

  /* Interactive breeze nudge on overhead leaf shadow */
  vec2 gustShift = vec2(0.0);
  if (uPointer.z > 0.002) {
    vec2 dp = (uv - uPointer.xy) * vec2(uAspect, 1.0);
    float dist = length(dp);
    float f = smoothstep(0.30, 0.0, dist) * uPointer.z;
    vec2 pdir = dist > 0.0005 ? dp / dist : vec2(0.0);
    gustShift += pdir * f * 0.028;
  }
  gustShift += (evalClickWave(uv, uRipple0, uAspect) + evalClickWave(uv, uRipple1, uAspect) + evalClickWave(uv, uRipple2, uAspect)) * 0.018;

  /* Sample two drifting soft optical canopy layers (B channel) so dappled sunlight breathes across grass tufts */
  vec2 d1 = (canopyDrift(sampleWorldP, uTime, uWind, uAspect, 0.0) - gustShift) / vec2(max(0.2, uAspect), 1.0);
  vec2 d2 = (canopyDrift(sampleWorldP, uTime, uWind, uAspect, 1.0) - gustShift * 0.65) / vec2(max(0.2, uAspect), 1.0);
  float sA = textureLod(uShadowTex, clamp(coverShadowUv(uv + d1, uAspect), 0.0, 1.0), 0.0).b;
  float sB = textureLod(uShadowTex, clamp(coverShadowUv(uv + d2, uAspect), 0.0, 1.0), 0.0).b;

  /* Optical canopy aperture breathing: sunlit pools organically open and close as overlapping boughs sway */
  float open = smoothstep(0.25, 0.75, vnoise(sampleWorldP * 3.0 + vec2(uTime * 0.25, uTime * 0.18)));
  float lightVal = mix(min(sA, sB), max(sA, sB), mix(0.30, 0.70, open));
  lightVal *= 1.0 + 0.04 * uWind * sin(uTime * 0.37);
  float L = smoothstep(0.07, 0.76, lightVal);

  /* Individual blade hue/light variation + sunlit sheen when wind bends blades flat */
  L = clamp(L + (aAttr.x - 0.5) * 0.14 + 0.075 * min(length(lean), 1.0) * min(uBend * 48.0, 1.0), 0.0, 1.0);
  if (uSteps > 0.5) {
    L = clamp((floor(L * uSteps + (aAttr.y - 0.5) * 0.48) + 0.5) / uSteps, 0.0, 1.0);
  }
  vec3 tint = L < 0.5 ? mix(uShade, uMid, L * 2.0) : mix(uMid, uLit, L * 2.0 - 1.0);
  vColor = tint * (0.91 + 0.18 * aAttr.z);

  float minWid = 1.35 / max(1.0, uHeightPx);
  float wid = max(uWid * (0.62 + 0.78 * aAttr.x), minWid) * (1.0 - pow(abs(sc * 2.0), 2.4));
  pos += nrm * aStrip.y * wid * 0.5;

  vCoords = vec3(s, aStrip.y, aAttr.w);
  vec2 ndc = (pos + uMargin) / vec2(uAspect + 2.0 * uMargin, 1.0 + 2.0 * uMargin);
  gl_Position = vec4(ndc.x * 2.0 - 1.0, 1.0 - ndc.y * 2.0, 0.0, 1.0);
}
`;

const STROKE_FRAG = `#version 300 es
precision highp float;
in vec3 vColor;
in vec3 vCoords;

uniform float uAlpha;
uniform float uSoft;
uniform float uTooth;

out vec4 fragOut;

float h21(vec2 p) {
  vec2 k = fract(p * vec2(0.1031, 0.11369));
  k += dot(k, k.yx + 33.33);
  return fract((k.x + k.y) * k.x);
}

float vnoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(h21(i), h21(i + vec2(1.0, 0.0)), u.x),
    mix(h21(i + vec2(0.0, 1.0)), h21(i + vec2(1.0, 1.0)), u.x),
    u.y
  );
}

void main() {
  float a = uAlpha * smoothstep(1.0, 1.0 - uSoft, abs(vCoords.y));
  /* Cold-press paper tooth & longitudinal dry-brush streaks for crayon/pastel/grass tactile feel */
  float tooth = vnoise(gl_FragCoord.xy * 0.42) * 0.6 + vnoise(gl_FragCoord.xy * 1.12) * 0.4;
  float streak = vnoise(vec2(vCoords.y * 2.5 + vCoords.z * 42.0, vCoords.x * 5.2));
  a *= mix(1.0, smoothstep(0.28, 0.58, tooth * 0.7 + streak * 0.3), uTooth);
  if (a <= 0.004) discard;
  fragOut = vec4(vColor, a);
}
`;

/* Fullscreen architectural paper shader (also serves as solid bleed undercoat for hero backgrounds). */
const PAPER_VERT = `#version 300 es
precision highp float;
layout(location = 0) in vec2 aQuad;
out vec2 vUv;
void main() {
  vUv = vec2(aQuad.x * 0.5 + 0.5, 0.5 - aQuad.y * 0.5);
  gl_Position = vec4(aQuad, 0.0, 1.0);
}
`;

const PAPER_FRAG = `#version 300 es
precision highp float;
in vec2 vUv;

uniform sampler2D uShadowTex;
uniform vec2 uRes;
uniform float uTime;
uniform float uWind;
uniform float uAspect;
uniform float uEdge;
uniform float uSeed;
uniform float uMode; /* 0 = full paper mode, 1 = bleed undercoat behind strokes */
uniform vec2 uSun;

uniform vec3 uLitBase;
uniform vec3 uLitHigh;
uniform vec3 uLitMid;
uniform vec3 uShadeBase;
uniform vec3 uShadeDeep;
uniform vec3 uShadeMid;
uniform vec3 uBloom;
uniform float uBloomAlpha;
uniform float uShadowAlpha;

uniform vec4 uPointer;
uniform vec2 uPointerVel;
uniform vec4 uRipple0;
uniform vec4 uRipple1;
uniform vec4 uRipple2;

out vec4 fragOut;
${GLSL_WIND}

float fbm3(vec2 p) {
  float sum = 0.0;
  float amp = 0.54;
  mat2 m = mat2(0.82, 0.57, -0.57, 0.82);
  for (int i = 0; i < 3; i++) {
    sum += amp * vnoise(p);
    p = m * p * 2.04 + vec2(11.3, 7.1);
    amp *= 0.48;
  }
  return sum;
}

void main() {
  vec2 uv = vUv;
  vec2 worldP = vec2(uv.x * uAspect, uv.y);

  vec2 gustShift = vec2(0.0);
  if (uPointer.z > 0.002) {
    vec2 dp = (uv - uPointer.xy) * vec2(uAspect, 1.0);
    float dist = length(dp);
    float f = smoothstep(0.30, 0.0, dist) * uPointer.z;
    vec2 pdir = dist > 0.0005 ? dp / dist : vec2(0.0);
    gustShift += pdir * f * 0.025;
  }
  gustShift += (evalClickWave(uv, uRipple0, uAspect) + evalClickWave(uv, uRipple1, uAspect) + evalClickWave(uv, uRipple2, uAspect)) * 0.016;

  /* Sample independent near (R) and high (G) canopy lightmap channels for zero-ghosting dappled light */
  vec2 d1 = (canopyDrift(worldP, uTime, uWind, uAspect, 0.0) - gustShift) / vec2(max(0.2, uAspect), 1.0);
  vec2 d2 = (canopyDrift(worldP, uTime, uWind, uAspect, 1.0) - gustShift * 0.65) / vec2(max(0.2, uAspect), 1.0);
  float sNear = texture(uShadowTex, clamp(coverShadowUv(uv + d1, uAspect), 0.0, 1.0)).r;
  float sHigh = texture(uShadowTex, clamp(coverShadowUv(uv + d2, uAspect), 0.0, 1.0)).g;

  float lightVal = sNear * mix(1.0, sHigh, 0.72);
  lightVal *= 1.0 + 0.028 * uWind * sin(uTime * 0.37 + worldP.x * 0.6);
  float L = smoothstep(0.08, 0.86, lightVal);
  float shadow = 1.0 - L;

  if (uMode > 0.5) {
    /* Seamless solid tonal basecoat behind bleed-mode strokes so zero gaps show at edges */
    vec3 under = L < 0.5 ? mix(uShadeBase, uLitMid, L * 2.0) : mix(uLitMid, uLitBase, L * 2.0 - 1.0);
    fragOut = vec4(under, 1.0);
    return;
  }

  float seedOff = mod(uSeed * 1.73, 31.0);
  float sunGrad = clamp(dot(uv - 0.5, vec2(-uSun.x, uSun.y)) * 0.7 + 0.5, 0.0, 1.0);
  float grain = vnoise(worldP * 240.0 + seedOff) * 0.62 + vnoise(worldP * 480.0 + seedOff + 4.7) * 0.38;

  vec3 litPaper = mix(uLitMid, uLitBase, 0.45 + 0.55 * sunGrad);
  litPaper = mix(litPaper, uLitHigh, smoothstep(0.42, 0.88, grain) * 0.42);

  vec3 shadePaper = mix(uShadeMid, uShadeBase, smoothstep(0.18, 0.68, shadow));
  shadePaper = mix(shadePaper, uShadeDeep, smoothstep(0.62, 0.96, shadow));
  shadePaper *= 0.96 + 0.08 * grain;

  vec3 col = mix(litPaper, shadePaper, clamp(shadow * uShadowAlpha, 0.0, 1.0));
  col += uBloom * (L * uBloomAlpha * 0.35);

  float alpha = 1.0;
  if (uEdge > 0.5) {
    /* Handmade deckle cotton paper border for organic swatch mode */
    vec2 pad = vec2(0.058, 0.068);
    vec2 c = abs(uv - 0.5) - (vec2(0.5) - pad);
    float boxDist = max(c.x, c.y);
    float deckle = (fbm3(worldP * 30.0 + seedOff) - 0.45) * 0.011 + (vnoise(worldP * 140.0 + seedOff) - 0.5) * 0.0035;
    float px = 1.4 / max(1.0, min(uRes.x, uRes.y));
    alpha = 1.0 - smoothstep(-px, px, boxDist - deckle);
  }
  fragOut = vec4(clamp(col, 0.0, 1.0), alpha);
}
`;

export const LEAF_SHADOW_MAP_WIDTH = 768;
export const LEAF_SHADOW_MAP_HEIGHT = 576;

interface ProceduralBoughSpec {
  /** Anchor in normalized [0..1] space (may start off-frame). */
  ax: number;
  ay: number;
  /** Sweep vector in normalized space. */
  dx: number;
  dy: number;
  /** Gentle quadratic arch perpendicular to sweep. */
  arch: number;
  /** Relative scale for twig reach and cluster fullness. */
  scale: number;
  /** Minimum canopy density at which this bough appears. */
  minD: number;
  /** Number of forked secondary twigs sprouting along this bough. */
  twigs: number;
  /** Sub-depth inside the layer (0 = crisper foreground twig, 1 = slightly softer mid twig). */
  subDepth: 0 | 1;
}

/** Evaluates position and tangent angle along a quadratic Bezier branch at t in [0, 1]. */
function evalQuadCurve(
  x0: number,
  y0: number,
  cx: number,
  cy: number,
  x1: number,
  y1: number,
  t: number,
): { x: number; y: number; ang: number } {
  const mt = 1 - t;
  const x = mt * mt * x0 + 2 * mt * t * cx + t * t * x1;
  const y = mt * mt * y0 + 2 * mt * t * cy + t * t * y1;
  const tx = 2 * mt * (cx - x0) + 2 * t * (x1 - cx);
  const ty = 2 * mt * (cy - y0) + 2 * t * (y1 - cy);
  return { x, y, ang: Math.atan2(ty, tx) };
}

/** Draws a naturally tapering curved twig or bough spine between two points. */
function drawTaperedBranch(
  ctx: CanvasRenderingContext2D,
  x0: number,
  y0: number,
  cx: number,
  cy: number,
  x1: number,
  y1: number,
  startWidth: number,
  endWidth: number,
  alpha: number,
): void {
  const segs = 5;
  ctx.strokeStyle = `rgba(0, 0, 0, ${alpha.toFixed(3)})`;
  ctx.lineCap = "round";
  let prev = evalQuadCurve(x0, y0, cx, cy, x1, y1, 0);
  for (let i = 1; i <= segs; i++) {
    const u = i / segs;
    const cur = evalQuadCurve(x0, y0, cx, cy, x1, y1, u);
    ctx.lineWidth = startWidth + (endWidth - startWidth) * ((i - 0.5) / segs);
    ctx.beginPath();
    ctx.moveTo(prev.x, prev.y);
    ctx.lineTo(cur.x, cur.y);
    ctx.stroke();
    prev = cur;
  }
}

/**
 * Draws a single deciduous botanical leaf with a short petiole stem, pointed acuminate tip,
 * slight organic asymmetry, and subtle margin undulation (oak/olive/birch/beech feel).
 */
function drawBotanicalLeaf(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  len: number,
  wid: number,
  rot: number,
  curve: number,
  shape: 0 | 1 | 2,
  petioleLen: number,
  alpha: number,
): void {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(rot);

  if (petioleLen > 0.6) {
    ctx.strokeStyle = `rgba(0, 0, 0, ${(alpha * 0.72).toFixed(3)})`;
    ctx.lineWidth = Math.max(0.85, Math.min(1.5, len * 0.045));
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(petioleLen + 1.2, 0);
    ctx.stroke();
  }

  ctx.translate(petioleLen, 0);
  ctx.fillStyle = `rgba(0, 0, 0, ${alpha.toFixed(3)})`;
  const cShift = wid * curve;

  ctx.beginPath();
  ctx.moveTo(0, 0);
  if (shape === 0) {
    /* Classic ovate-pointed birch/beech leaf: fuller near base, crisp tapered tip */
    ctx.bezierCurveTo(len * 0.22, -wid * 1.02 + cShift, len * 0.66, -wid * 0.88 + cShift * 0.55, len, 0);
    ctx.bezierCurveTo(len * 0.66, wid * 0.84 + cShift * 0.45, len * 0.22, wid * 0.98 + cShift, 0, 0);
  } else if (shape === 1) {
    /* Slender olive/willow leaf with subtle S-bend */
    const sw = wid * 0.78;
    ctx.bezierCurveTo(len * 0.28, -sw + cShift * 0.8, len * 0.72, -sw * 0.68 - cShift * 0.35, len, 0);
    ctx.bezierCurveTo(len * 0.72, sw * 0.72 - cShift * 0.35, len * 0.28, sw + cShift * 0.8, 0, 0);
  } else {
    /* Gently undulating / subtly serrated deciduous margin (two cubic lobes per side) */
    ctx.bezierCurveTo(len * 0.16, -wid * 0.95 + cShift * 0.7, len * 0.38, -wid * 1.12 + cShift * 0.8, len * 0.56, -wid * 0.76 + cShift * 0.4);
    ctx.bezierCurveTo(len * 0.72, -wid * 0.86 + cShift * 0.3, len * 0.88, -wid * 0.38 + cShift * 0.15, len, 0);
    ctx.bezierCurveTo(len * 0.88, wid * 0.36 + cShift * 0.15, len * 0.72, wid * 0.84 + cShift * 0.3, len * 0.56, wid * 0.74 + cShift * 0.4);
    ctx.bezierCurveTo(len * 0.38, wid * 1.08 + cShift * 0.8, len * 0.16, wid * 0.92 + cShift * 0.7, 0, 0);
  }
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

/** Paints a natural forward-reaching terminal leaf spray (3..6 leaves) fanning outward from a twig tip — never a round pom-pom ball. */
function drawTerminalCluster(
  ctx: CanvasRenderingContext2D,
  tx: number,
  ty: number,
  tipAng: number,
  count: number,
  minLen: number,
  maxLen: number,
  alphaMin: number,
  alphaMax: number,
  rng: () => number,
): void {
  const spread = 1.28 + rng() * 0.42;
  for (let i = 0; i < count; i++) {
    const frac = count > 1 ? i / (count - 1) - 0.5 : 0;
    const isCenter = Math.abs(frac) < 0.2;
    const rot = tipAng + frac * spread + (rng() - 0.5) * 0.18;
    const lenBase = minLen + rng() * (maxLen - minLen);
    const len = lenBase * (isCenter ? 1.12 : 0.76 + rng() * 0.24);
    const aspect = 0.28 + rng() * 0.18;
    const wid = len * aspect;
    const shape = (rng() < 0.44 ? 0 : rng() < 0.72 ? 2 : 1) as 0 | 1 | 2;
    const petiole = 2.4 + rng() * 3.8;
    // Offset outer leaves slightly back along the shoot so the spray reads as an elongated botanical tip, not a circular blob
    const back = Math.abs(frac) * 10;
    const ox = -Math.cos(tipAng) * back + (rng() - 0.5) * 3.0;
    const oy = -Math.sin(tipAng) * back + (rng() - 0.5) * 3.0;
    const alpha = alphaMin + rng() * (alphaMax - alphaMin);
    drawBotanicalLeaf(ctx, tx + ox, ty + oy, len, wid, rot, (rng() - 0.5) * 0.38, shape, petiole, alpha);
  }
}

/** Paints alternating & loosely paired leaves along a curving twig so branches read as continuous, airy leafy boughs. */
function populateTwigFoliage(
  ctx: CanvasRenderingContext2D,
  x0: number,
  y0: number,
  cx: number,
  cy: number,
  x1: number,
  y1: number,
  scale: number,
  density: number,
  leafRange: readonly [number, number],
  alphaRange: readonly [number, number],
  rng: () => number,
  nodeDensity = 1.0,
): void {
  const chord = Math.hypot(x1 - x0, y1 - y0);
  const nodes = Math.max(3, Math.round((chord / 17.5) * (0.76 + density * 0.44) * nodeDensity));
  const startSide = rng() > 0.5 ? 1 : -1;

  for (let i = 0; i < nodes; i++) {
    const u = 0.12 + ((i + 0.15 + rng() * 0.55) / nodes) * 0.80;
    const lp = evalQuadCurve(x0, y0, cx, cy, x1, y1, Math.min(0.95, u));
    const side = i % 2 === 0 ? startSide : -startSide;
    const taper = 0.82 + 0.26 * (1 - u * 0.42);
    const len = (leafRange[0] + rng() * (leafRange[1] - leafRange[0])) * scale * taper;
    const wid = len * (0.28 + rng() * 0.20);
    // Forward-sweeping botanical insertion angle (25..58 deg) keeps leaves clearly silhouetted along the shoot
    const rot = lp.ang + side * (0.44 + rng() * 0.58) + (rng() - 0.5) * 0.20;
    const shape = (rng() < 0.44 ? 0 : rng() < 0.74 ? 2 : 1) as 0 | 1 | 2;
    const alpha = alphaRange[0] + rng() * (alphaRange[1] - alphaRange[0]);
    const petiole = 2.2 + rng() * 4.0;
    drawBotanicalLeaf(ctx, lp.x, lp.y, len, wid, rot, (rng() - 0.5) * 0.40, shape, petiole, alpha);

    // Frequent opposite companion leaf for natural deciduous fullness without circular clumping
    if (rng() < 0.54 + density * 0.24) {
      const cLen = len * (0.70 + rng() * 0.28);
      const cWid = cLen * (0.28 + rng() * 0.20);
      const cRot = lp.ang - side * (0.48 + rng() * 0.62) + (rng() - 0.5) * 0.24;
      const cShape = (rng() < 0.48 ? 0 : rng() < 0.76 ? 2 : 1) as 0 | 1 | 2;
      const cAlpha = alphaRange[0] + rng() * (alphaRange[1] - alphaRange[0]);
      drawBotanicalLeaf(ctx, lp.x + (rng() - 0.5) * 3, lp.y + (rng() - 0.5) * 3, cLen, cWid, cRot, (rng() - 0.5) * 0.36, cShape, 2.0 + rng() * 3.4, cAlpha);
    }
  }

  const tip = evalQuadCurve(x0, y0, cx, cy, x1, y1, 0.98);
  const tipCount = 3 + Math.floor(rng() * (1.8 + density * 1.4));
  drawTerminalCluster(
    ctx,
    x1,
    y1,
    tip.ang,
    Math.min(5, tipCount),
    leafRange[0] * 0.86 * scale,
    leafRange[1] * 0.94 * scale,
    alphaRange[0],
    alphaRange[1],
    rng,
  );
}

/** Renders one complete branched botanical canopy layer onto an unblurred padded scratch canvas, then composites with solar penumbra blur. */
function renderCanopyLayer(
  targetCtx: CanvasRenderingContext2D,
  w: number,
  h: number,
  relRad: number,
  density: number,
  boughs: readonly ProceduralBoughSpec[],
  blurs: readonly [number, number],
  leafRange: readonly [number, number],
  alphaRange: readonly [number, number],
  branchWidths: readonly [number, number],
  seed: number,
): void {
  const pad = 32;
  const sw = w + pad * 2;
  const sh = h + pad * 2;
  const scratch = document.createElement("canvas");
  scratch.width = sw;
  scratch.height = sh;
  const sctx = scratch.getContext("2d");
  if (!sctx) return;

  const rng = mulberry32(seed);

  // Render softer sub-depth (1) first, then crisper foreground twigs (0) on top
  for (const subDepth of [1, 0] as const) {
    sctx.setTransform(1, 0, 0, 1, 0, 0);
    sctx.clearRect(0, 0, sw, sh);
    sctx.save();
    sctx.translate(pad + w * 0.5, pad + h * 0.5);
    sctx.rotate(relRad * 0.45);
    sctx.translate(-w * 0.5, -h * 0.5);

    let drewAny = false;
    for (const b of boughs) {
      if (b.subDepth !== subDepth || density < b.minD - 0.04) continue;
      drewAny = true;

      const ax = (b.ax + (rng() - 0.5) * 0.024) * w;
      const ay = (b.ay + (rng() - 0.5) * 0.024) * h;
      const bx = ax + b.dx * w * (0.94 + rng() * 0.14);
      const by = ay + b.dy * h * (0.94 + rng() * 0.14);
      const lenB = Math.hypot(bx - ax, by - ay);
      const nx = -(by - ay) / Math.max(1, lenB);
      const ny = (bx - ax) / Math.max(1, lenB);
      const cx = (ax + bx) * 0.5 + nx * b.arch * lenB + (rng() - 0.5) * 16;
      const cy = (ay + by) * 0.5 + ny * b.arch * lenB + (rng() - 0.5) * 16;

      // Primary curved tapered bough spine (clearly visible structural connection!)
      drawTaperedBranch(
        sctx,
        ax,
        ay,
        cx,
        cy,
        bx,
        by,
        branchWidths[0] * b.scale,
        branchWidths[1] * b.scale,
        Math.min(0.96, alphaRange[1] * 0.94),
      );

      // Foliage directly along the primary bough spine so branches never look bare or broken
      populateTwigFoliage(sctx, ax, ay, cx, cy, bx, by, b.scale * 0.96, density, leafRange, alphaRange, rng, 0.72);

      // Forked secondary branches sprouting alternately along the primary bough
      const twigCount = Math.max(3, Math.round(b.twigs * (0.85 + density * 0.30)));
      const startSide = rng() > 0.5 ? 1 : -1;
      for (let ti = 0; ti < twigCount; ti++) {
        const u = 0.14 + ((ti + 0.18 + rng() * 0.52) / twigCount) * 0.78;
        const pt = evalQuadCurve(ax, ay, cx, cy, bx, by, Math.min(0.94, u));
        const side = ti % 2 === 0 ? startSide : -startSide;
        const forkAng = pt.ang + side * (0.42 + rng() * 0.44);
        const twigLen = (68 + rng() * 78) * b.scale * (1.08 - u * 0.34);
        const tx = pt.x + Math.cos(forkAng) * twigLen;
        const ty = pt.y + Math.sin(forkAng) * twigLen;
        const tArch = side * (0.06 + rng() * 0.14) * twigLen;
        const tcx = (pt.x + tx) * 0.5 - Math.sin(forkAng) * tArch;
        const tcy = (pt.y + ty) * 0.5 + Math.cos(forkAng) * tArch;

        drawTaperedBranch(
          sctx,
          pt.x,
          pt.y,
          tcx,
          tcy,
          tx,
          ty,
          Math.max(2.0, branchWidths[1] * 1.65 * b.scale),
          Math.max(1.1, branchWidths[1] * 0.65),
          Math.min(0.94, alphaRange[1] * 0.88),
        );

        populateTwigFoliage(sctx, pt.x, pt.y, tcx, tcy, tx, ty, b.scale * 0.94, density, leafRange, alphaRange, rng, 0.88);

        // Tertiary side fork on longer twigs for authentic lacy silhouette branching
        if (twigLen > 84 && rng() < 0.55 + density * 0.25) {
          const midPt = evalQuadCurve(pt.x, pt.y, tcx, tcy, tx, ty, 0.42 + rng() * 0.18);
          const subSide = rng() > 0.5 ? 1 : -1;
          const subAng = midPt.ang + subSide * (0.46 + rng() * 0.42);
          const subLen = (36 + rng() * 34) * b.scale;
          const sx = midPt.x + Math.cos(subAng) * subLen;
          const sy = midPt.y + Math.sin(subAng) * subLen;
          const scx = (midPt.x + sx) * 0.5 - Math.sin(subAng) * subSide * subLen * 0.1;
          const scy = (midPt.y + sy) * 0.5 + Math.cos(subAng) * subSide * subLen * 0.1;
          drawTaperedBranch(sctx, midPt.x, midPt.y, scx, scy, sx, sy, 1.7, 0.9, Math.min(0.9, alphaRange[1] * 0.82));
          populateTwigFoliage(sctx, midPt.x, midPt.y, scx, scy, sx, sy, b.scale * 0.84, density, leafRange, alphaRange, rng, 0.95);
        }
      }
    }

    sctx.restore();
    if (!drewAny) continue;

    // Single optical solar-penumbra blur pass per sub-depth onto target lightmap
    targetCtx.save();
    const blurPx = blurs[subDepth];
    try {
      targetCtx.filter = blurPx > 0.15 ? `blur(${blurPx.toFixed(2)}px)` : "none";
    } catch {
      targetCtx.filter = "none";
    }
    targetCtx.drawImage(scratch, -pad, -pad);
    targetCtx.restore();
  }
}

/**
 * Generates a high-resolution 768x576 dual-channel RGBA procedural botanical canopy lightmap:
 * - Red channel (R): Near / lower crisp focal twigs & clustered smaller leaves (16-34px) with crisp penumbra blur.
 * - Green channel (G): High / upper canopy built with an independent seed & distinct branch geometry with softer atmospheric blur.
 * - Blue channel (B): Optical composite preview (for inspection/debugging).
 * Zero circular radial-gradient blobs and zero punched circular apertures: dappled sunlit pinholes emerge purely
 * between naturally overlapping twigs, alternating leaf pairs, and elongated botanical sprays.
 */
export function bakeBotanicalShadowMap(density: number, softness: number, angleDeg: number, seed: number): HTMLCanvasElement {
  const w = LEAF_SHADOW_MAP_WIDTH;
  const h = LEAF_SHADOW_MAP_HEIGHT;

  const outCv = document.createElement("canvas");
  outCv.width = w;
  outCv.height = h;
  const outCtx = outCv.getContext("2d");
  if (!outCtx) return outCv;

  const nearCv = document.createElement("canvas");
  nearCv.width = w;
  nearCv.height = h;
  const nearCtx = nearCv.getContext("2d");

  const highCv = document.createElement("canvas");
  highCv.width = w;
  highCv.height = h;
  const highCtx = highCv.getContext("2d");

  if (!nearCtx || !highCtx) {
    outCtx.fillStyle = "#ffffff";
    outCtx.fillRect(0, 0, w, h);
    return outCv;
  }

  // Sunlit white base for both independent optical transmittance layers
  nearCtx.fillStyle = "#ffffff";
  nearCtx.fillRect(0, 0, w, h);
  highCtx.fillStyle = "#ffffff";
  highCtx.fillRect(0, 0, w, h);

  const relRad = (((Number.isFinite(angleDeg) ? angleDeg : -35) + 35) * Math.PI) / 180;

  // Near / Lower Canopy (R): cohesive overhanging tree boughs from upper-right, top-center & right edge,
  // sending graceful diagonal lacy branches across the frame while keeping lower-left & bottom-right clearings luminous.
  const nearBoughs: readonly ProceduralBoughSpec[] = [
    // Rich upper-right overhanging crown (spaced just enough for sparkling interstitial komorebi pinholes)
    { ax: 1.06, ay: -0.02, dx: -0.52, dy: 0.28, arch: -0.10, scale: 1.04, minD: 0.20, twigs: 5, subDepth: 1 },
    { ax: 0.88, ay: -0.06, dx: -0.36, dy: 0.36, arch: 0.10, scale: 1.02, minD: 0.20, twigs: 4, subDepth: 0 },
    { ax: 1.07, ay: 0.20, dx: -0.46, dy: 0.20, arch: 0.08, scale: 1.00, minD: 0.20, twigs: 5, subDepth: 0 },
    { ax: 0.64, ay: -0.06, dx: -0.30, dy: 0.36, arch: -0.09, scale: 0.96, minD: 0.20, twigs: 4, subDepth: 1 },
    // Sweeping diagonal central boughs (lacy leaf-covered twigs extending into bright sunlit pockets)
    { ax: 1.04, ay: 0.42, dx: -0.46, dy: 0.22, arch: -0.09, scale: 0.94, minD: 0.20, twigs: 4, subDepth: 0 },
    { ax: 0.78, ay: 0.22, dx: -0.42, dy: 0.42, arch: 0.11, scale: 0.94, minD: 0.20, twigs: 4, subDepth: 0 },
    { ax: 0.50, ay: -0.04, dx: -0.24, dy: 0.30, arch: 0.08, scale: 0.88, minD: 0.24, twigs: 4, subDepth: 1 },
    { ax: 0.68, ay: 0.48, dx: -0.34, dy: 0.36, arch: -0.08, scale: 0.88, minD: 0.26, twigs: 4, subDepth: 0 },
    // Delicate upper-left framing branch (keeps lower-left quadrant brightly sunlit for effortless Hero readability)
    { ax: 0.22, ay: -0.06, dx: -0.18, dy: 0.28, arch: 0.08, scale: 0.84, minD: 0.24, twigs: 3, subDepth: 1 },
    { ax: -0.05, ay: 0.06, dx: 0.26, dy: 0.20, arch: -0.08, scale: 0.82, minD: 0.28, twigs: 3, subDepth: 0 },
    // Mid-lower & right-flank dappled branches (leaving bottom-right corner airy)
    { ax: 0.84, ay: 0.56, dx: -0.34, dy: 0.30, arch: 0.08, scale: 0.86, minD: 0.36, twigs: 4, subDepth: 0 },
    { ax: 0.44, ay: 0.24, dx: -0.26, dy: 0.28, arch: -0.08, scale: 0.84, minD: 0.44, twigs: 3, subDepth: 1 },
    // Higher-density canopy expansion (density 0.56..1.0)
    { ax: 0.36, ay: 0.48, dx: -0.24, dy: 0.26, arch: 0.07, scale: 0.82, minD: 0.58, twigs: 3, subDepth: 1 },
    { ax: 1.04, ay: 0.64, dx: -0.34, dy: 0.22, arch: -0.07, scale: 0.82, minD: 0.64, twigs: 3, subDepth: 1 },
    { ax: -0.05, ay: 0.32, dx: 0.26, dy: 0.20, arch: 0.07, scale: 0.78, minD: 0.70, twigs: 3, subDepth: 0 },
    { ax: 0.54, ay: 0.76, dx: -0.26, dy: 0.20, arch: 0.08, scale: 0.80, minD: 0.78, twigs: 3, subDepth: 0 },
  ];

  // High / Upper Canopy (G): completely independent seed & distinct high-crown bough geometry.
  // Forms a cohesive, organically scalloped atmospheric upper canopy behind the crisp near twigs.
  const highBoughs: readonly ProceduralBoughSpec[] = [
    // Deep upper-right & top-center upper crown (independent anchor positions and angles from R!)
    { ax: 0.96, ay: -0.07, dx: -0.54, dy: 0.44, arch: 0.12, scale: 1.18, minD: 0.20, twigs: 5, subDepth: 1 },
    { ax: 1.08, ay: 0.08, dx: -0.58, dy: 0.36, arch: -0.10, scale: 1.16, minD: 0.20, twigs: 5, subDepth: 0 },
    { ax: 0.76, ay: -0.07, dx: -0.40, dy: 0.48, arch: -0.09, scale: 1.12, minD: 0.20, twigs: 5, subDepth: 1 },
    { ax: 0.48, ay: -0.06, dx: -0.28, dy: 0.38, arch: 0.10, scale: 1.02, minD: 0.20, twigs: 4, subDepth: 0 },
    // Independent sweeping high mid-canopy boughs
    { ax: 1.06, ay: 0.30, dx: -0.54, dy: 0.32, arch: 0.08, scale: 1.06, minD: 0.20, twigs: 5, subDepth: 0 },
    { ax: 0.68, ay: 0.28, dx: -0.34, dy: 0.46, arch: -0.11, scale: 1.00, minD: 0.22, twigs: 4, subDepth: 1 },
    { ax: 0.90, ay: 0.48, dx: -0.42, dy: 0.30, arch: -0.08, scale: 0.96, minD: 0.26, twigs: 4, subDepth: 0 },
    // Upper-left high crown fringe
    { ax: 0.14, ay: -0.06, dx: 0.24, dy: 0.30, arch: -0.08, scale: 0.92, minD: 0.24, twigs: 3, subDepth: 1 },
    { ax: 0.36, ay: 0.14, dx: -0.26, dy: 0.30, arch: 0.08, scale: 0.88, minD: 0.34, twigs: 3, subDepth: 0 },
    // Lower-center soft depth
    { ax: 0.62, ay: 0.60, dx: -0.28, dy: 0.32, arch: 0.09, scale: 0.92, minD: 0.38, twigs: 4, subDepth: 1 },
    // Higher-density atmospheric canopy expansion
    { ax: 1.02, ay: 0.64, dx: -0.38, dy: 0.24, arch: 0.08, scale: 0.88, minD: 0.54, twigs: 3, subDepth: 1 },
    { ax: 0.26, ay: 0.40, dx: -0.22, dy: 0.28, arch: -0.08, scale: 0.84, minD: 0.62, twigs: 3, subDepth: 0 },
    { ax: -0.06, ay: 0.22, dx: 0.30, dy: 0.26, arch: 0.09, scale: 0.84, minD: 0.70, twigs: 3, subDepth: 1 },
    { ax: 0.44, ay: 0.72, dx: -0.26, dy: 0.22, arch: -0.08, scale: 0.86, minD: 0.78, twigs: 3, subDepth: 0 },
  ];

  // Crisp focal penumbra for near canopy (R) and broader atmospheric penumbra for high canopy (G)
  const nearBaseBlur = 1.0 + softness * 2.8;
  const highBaseBlur = 3.8 + softness * 7.2;

  renderCanopyLayer(
    nearCtx,
    w,
    h,
    relRad,
    density,
    nearBoughs,
    [nearBaseBlur * 0.78, nearBaseBlur * 1.15],
    [16, 34],
    [0.72, 0.96],
    [6.2, 1.9],
    seed * 7919 + 131,
  );

  renderCanopyLayer(
    highCtx,
    w,
    h,
    relRad,
    density,
    highBoughs,
    [highBaseBlur * 0.88, highBaseBlur * 1.18],
    [24, 42],
    [0.42, 0.72],
    [7.4, 2.4],
    seed * 13007 + 9173,
  );

  // Soft optical canopy (B) for tactile grass/meadow/crayon/pastel surfaces:
  // Continuous multi-octave domain-warped fBm canopy light field (100% procedural, zero circles, zero detached dots!).
  // Produces photographic tall-tree light transmittance: deep overhanging shade in upper-right, wide organically
  // dappled mid-tone transition across center-right, and gentle anisotropic branch ripples sweeping across the sunlit left meadow.
  const softCv = document.createElement("canvas");
  softCv.width = w;
  softCv.height = h;
  const softCtx = softCv.getContext("2d");
  if (softCtx) {
    const sw = 256;
    const sh = 192;
    const rawCv = document.createElement("canvas");
    rawCv.width = sw;
    rawCv.height = sh;
    const rctx = rawCv.getContext("2d");
    if (rctx) {
      const img = rctx.createImageData(sw, sh);
      const data = img.data;

      // Fast deterministic 2D value noise & fBm seeded by component seed
      const sOffX = ((seed * 127.1) % 500) + 17.3;
      const sOffY = ((seed * 311.7) % 500) + 43.9;
      const hash2 = (ix: number, iy: number) => {
        const n = Math.sin(ix * 127.1 + iy * 311.7 + seed * 19.19) * 43758.5453123;
        return n - Math.floor(n);
      };
      const vnoise = (x: number, y: number) => {
        const ix = Math.floor(x);
        const iy = Math.floor(y);
        const fx = x - ix;
        const fy = y - iy;
        const ux = fx * fx * (3 - 2 * fx);
        const uy = fy * fy * (3 - 2 * fy);
        const a = hash2(ix, iy);
        const b = hash2(ix + 1, iy);
        const c = hash2(ix, iy + 1);
        const d = hash2(ix + 1, iy + 1);
        return a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy;
      };
      const fbm = (x: number, y: number, oct: number) => {
        let val = 0;
        let amp = 0.5;
        let freq = 1;
        for (let o = 0; o < oct; o++) {
          val += amp * vnoise(x * freq, y * freq);
          // Slight octave rotation prevents axis-aligned grid artifacts
          const nx = x * 0.8 - y * 0.6;
          const ny = x * 0.6 + y * 0.8;
          x = nx;
          y = ny;
          freq *= 2.04;
          amp *= 0.5;
        }
        return val;
      };
      const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);
      const sstep = (e0: number, e1: number, x: number) => {
        const t = clamp01((x - e0) / (e1 - e0));
        return t * t * (3 - 2 * t);
      };

      const ca = Math.cos(relRad * 0.45);
      const sa = Math.sin(relRad * 0.45);
      const densBias = (density - 0.55) * 0.52;

      for (let py = 0; py < sh; py++) {
        const v0 = py / (sh - 1);
        for (let px = 0; px < sw; px++) {
          const u0 = px / (sw - 1);
          // Rotate slightly around center for angle prop
          const ru = (u0 - 0.5) * ca - (v0 - 0.5) * sa + 0.5;
          const rv = (u0 - 0.5) * sa + (v0 - 0.5) * ca + 0.5;

          // 1. Domain warp so every canopy contour bends like real foliage clusters
          const wx = (fbm(ru * 2.6 + sOffX, rv * 2.6 + sOffY, 3) - 0.5) * 0.42;
          const wy = (fbm(ru * 2.6 + sOffX + 11.4, rv * 2.6 + sOffY + 7.2, 3) - 0.5) * 0.42;
          const u = ru + wx;
          const v = rv + wy;

          // 2. Macro asymmetric canopy envelope: deep forest crown across upper-right & mid-right, open sunlit clearing in lower-left
          const diag = u * 0.96 + (1 - v) * 0.76 - 0.44;
          const crownMass = sstep(-0.34, 0.66, diag + (fbm(u * 2.1 + 3.1, v * 2.1 + 5.7, 3) - 0.5) * 0.64 + densBias);

          // 3. Multi-frequency organic foliage clumps & irregular sunlit bokeh gaps across center & lower-right
          const foliageA = fbm(u * 4.2 + sOffX * 0.3, v * 4.2 + sOffY * 0.3, 4);
          const foliageB = fbm((u + 0.35) * 7.4 + sOffY * 0.2, (v - 0.2) * 7.4 + sOffX * 0.2, 3);
          const dapple = foliageA * 0.62 + foliageB * 0.38;

          // 4. Anisotropic horizontal-diagonal branch ribbons rippling gracefully across the sunlit upper-left & mid-left meadow
          const bu = ru * 0.93 + rv * 0.36;
          const bv = -ru * 0.36 + rv * 0.93;
          const bWarp = (fbm(ru * 2.8 + 21.0, rv * 2.8 + 9.0, 3) - 0.5) * 0.38;
          const streakNoise = fbm(bu * 1.9 + bWarp + 4.0, bv * 6.8 + bWarp * 1.3 + 13.0, 3);
          const leftRibbon = sstep(0.39, 0.72, streakNoise) * (1 - u0 * 0.32) * (0.82 - v0 * 0.26);

          // Subtle lower-left / bottom meadow grounding shade
          const bottomEdge = sstep(0.68, 1.0, v0 + (foliageA - 0.5) * 0.28) * 0.34;

          // 5. Combine into rich continuous optical shade density (0 = full warm sun, 1 = deep forest shade)
          // Broad dappled transition spans center & lower-right with lush mid-tone green interplay
          let shade = crownMass * (0.28 + 1.04 * sstep(0.24, 0.72, dapple));

          // Deep cohesive upper-right canopy massing (solid deep forest green with 1-2 soft sunlit glints)
          const topRightCore = sstep(0.32, 0.84, u0 * 0.76 + (1 - v0) * 0.72 - 0.36) * sstep(0.14, 0.48, dapple);
          shade = Math.max(shade, topRightCore * 0.98);

          // Weave graceful branch ribbons into the sunlit left half so zero areas look flat
          shade = Math.max(shade, leftRibbon * (0.58 + 0.62 * foliageA));
          shade = Math.min(1, shade + bottomEdge * (1 - shade * 0.65));

          // Convert to optical transmittance (1 = bright warm sun, 0 = deep forest shade)
          const light = clamp01(1 - shade);
          const lum = Math.round(clamp01(Math.pow(light, 0.96)) * 255);

          const idx = (py * sw + px) * 4;
          data[idx] = lum;
          data[idx + 1] = lum;
          data[idx + 2] = lum;
          data[idx + 3] = 255;
        }
      }
      rctx.putImageData(img, 0, 0);

      // Upscale smoothly with gentle solar penumbra blur (eliminates pixel edges while keeping rich mid-tone branch ribbons)
      const penumbra = Math.round(4 + softness * 6);
      softCtx.imageSmoothingEnabled = true;
      softCtx.imageSmoothingQuality = "high";
      softCtx.filter = `blur(${penumbra}px)`;
      softCtx.drawImage(rawCv, 0, 0, w, h);
      softCtx.filter = "none";
    }
  }

  // Pack R (near crisp canopy for paper), G (high soft canopy for paper), and B (broad optical canopy for grass/meadow)
  try {
    const nearData = nearCtx.getImageData(0, 0, w, h).data;
    const highData = highCtx.getImageData(0, 0, w, h).data;
    const softData = softCtx ? softCtx.getImageData(0, 0, w, h).data : highData;
    const packed = outCtx.createImageData(w, h);
    const dst = packed.data;
    const total = w * h * 4;
    for (let i = 0; i < total; i += 4) {
      dst[i] = nearData[i]!;
      dst[i + 1] = highData[i]!;
      dst[i + 2] = softData[i]!;
      dst[i + 3] = 255;
    }
    outCtx.putImageData(packed, 0, 0);
  } catch {
    outCtx.drawImage(nearCv, 0, 0);
  }

  return outCv;
}

export interface LeafWebGLRenderer {
  readonly kind: "webgl2";
  render: (params: LeafShaderParams) => void;
  destroy: () => void;
}

function compileShader(gl: WebGL2RenderingContext, type: number, source: string): WebGLShader | null {
  const sh = gl.createShader(type);
  if (!sh) return null;
  gl.shaderSource(sh, source);
  gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
    gl.deleteShader(sh);
    return null;
  }
  return sh;
}

function linkProgram(
  gl: WebGL2RenderingContext,
  vertSrc: string,
  fragSrc: string,
  feedbackVaryings?: string[],
): WebGLProgram | null {
  const vs = compileShader(gl, gl.VERTEX_SHADER, vertSrc);
  const fs = compileShader(gl, gl.FRAGMENT_SHADER, fragSrc);
  if (!vs || !fs) {
    if (vs) gl.deleteShader(vs);
    if (fs) gl.deleteShader(fs);
    return null;
  }
  const prog = gl.createProgram();
  if (!prog) {
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    return null;
  }
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  if (feedbackVaryings) {
    gl.transformFeedbackVaryings(prog, feedbackVaryings, gl.SEPARATE_ATTRIBS);
  }
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    gl.deleteProgram(prog);
    return null;
  }
  return prog;
}

/**
 * Initializes a zero-dependency WebGL2 instanced curved-stroke + Transform Feedback spring-physics
 * renderer for LeafShadow. Draws up to 135,000 real curved grass blades / wax crayon strokes /
 * velvety chalk pastel strokes over a procedural dual-layer drifting botanical canopy shadow map,
 * plus crisp architectural sunlit cotton paper mode. Returns `null` if WebGL2 is unavailable so
 * the component automatically uses its Canvas 2D fallback.
 */
export function createLeafWebGLRenderer(canvas: HTMLCanvasElement): LeafWebGLRenderer | null {
  let gl: WebGL2RenderingContext | null = null;
  try {
    gl = canvas.getContext("webgl2", {
      alpha: true,
      antialias: true,
      depth: false,
      stencil: false,
      premultipliedAlpha: false,
      preserveDrawingBuffer: false,
      powerPreference: "default",
    });
  } catch {
    return null;
  }
  if (!gl) return null;

  const simProg = linkProgram(gl, SIM_VERT, SIM_FRAG, ["vNextState"]);
  const strokeProg = linkProgram(gl, STROKE_VERT, STROKE_FRAG);
  const paperProg = linkProgram(gl, PAPER_VERT, PAPER_FRAG);
  if (!simProg || !strokeProg || !paperProg) {
    if (simProg) gl.deleteProgram(simProg);
    if (strokeProg) gl.deleteProgram(strokeProg);
    if (paperProg) gl.deleteProgram(paperProg);
    return null;
  }

  // 1. Shared tapered ribbon triangle strip (SEGS + 1 pairs)
  const stripVerts: number[] = [];
  for (let i = 0; i <= SEGS; i++) {
    const s = i / SEGS;
    stripVerts.push(s, -1, s, 1);
  }
  const stripBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, stripBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(stripVerts), gl.STATIC_DRAW);

  // 2. Fullscreen quad buffer for paper mode & bleed undercoat
  const quadBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, quadBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
  const quadVao = gl.createVertexArray();
  gl.bindVertexArray(quadVao);
  gl.bindBuffer(gl.ARRAY_BUFFER, quadBuf);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

  // 3. Per-stroke root + random attribute buffer (seeded deterministically)
  const strokeBuf = gl.createBuffer();
  const populateStrokes = (seedVal: number) => {
    const rng = mulberry32(seedVal * 9973 + 20261203);
    const data = new Float32Array(MAX_STROKES * 6);
    for (let i = 0; i < MAX_STROKES; i++) {
      const o = i * 6;
      data[o] = rng();
      data[o + 1] = rng();
      data[o + 2] = rng();
      data[o + 3] = rng();
      data[o + 4] = rng();
      data[o + 5] = rng();
    }
    gl!.bindBuffer(gl!.ARRAY_BUFFER, strokeBuf);
    gl!.bufferData(gl!.ARRAY_BUFFER, data, gl!.STATIC_DRAW);
  };
  let lastSeed = 13;
  populateStrokes(lastSeed);

  // 4. Ping-pong physics state buffers (tipOffset.xy, tipVelocity.xy)
  const stateBufs: [WebGLBuffer | null, WebGLBuffer | null] = [gl.createBuffer(), gl.createBuffer()];
  const zeroState = new Float32Array(MAX_STROKES * 4);
  for (const b of stateBufs) {
    gl.bindBuffer(gl.ARRAY_BUFFER, b);
    gl.bufferData(gl.ARRAY_BUFFER, zeroState, gl.DYNAMIC_COPY);
  }

  const buildVao = (stateBuf: WebGLBuffer | null, instanced: boolean): WebGLVertexArrayObject | null => {
    const vao = gl!.createVertexArray();
    gl!.bindVertexArray(vao);
    const div = instanced ? 1 : 0;
    if (instanced) {
      gl!.bindBuffer(gl!.ARRAY_BUFFER, stripBuf);
      gl!.enableVertexAttribArray(0);
      gl!.vertexAttribPointer(0, 2, gl!.FLOAT, false, 0, 0);
      gl!.vertexAttribDivisor(0, 0);
    }
    gl!.bindBuffer(gl!.ARRAY_BUFFER, strokeBuf);
    gl!.enableVertexAttribArray(1);
    gl!.vertexAttribPointer(1, 2, gl!.FLOAT, false, 24, 0);
    gl!.vertexAttribDivisor(1, div);

    gl!.enableVertexAttribArray(2);
    gl!.vertexAttribPointer(2, 4, gl!.FLOAT, false, 24, 8);
    gl!.vertexAttribDivisor(2, div);

    gl!.bindBuffer(gl!.ARRAY_BUFFER, stateBuf);
    gl!.enableVertexAttribArray(3);
    gl!.vertexAttribPointer(3, 4, gl!.FLOAT, false, 0, 0);
    gl!.vertexAttribDivisor(3, div);
    return vao;
  };

  const simVaos: [WebGLVertexArrayObject | null, WebGLVertexArrayObject | null] = [
    buildVao(stateBufs[0], false),
    buildVao(stateBufs[1], false),
  ];
  const drawVaos: [WebGLVertexArrayObject | null, WebGLVertexArrayObject | null] = [
    buildVao(stateBufs[0], true),
    buildVao(stateBufs[1], true),
  ];
  gl.bindVertexArray(null);
  gl.bindBuffer(gl.ARRAY_BUFFER, null);

  // 5. Procedural botanical canopy shadow texture
  const shadowTex = gl.createTexture();
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, shadowTex);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);

  let shadowKey = "";
  const ensureShadowMap = (density: number, softness: number, angle: number, seed: number) => {
    const key = `${density.toFixed(2)}:${softness.toFixed(2)}:${angle.toFixed(1)}:${seed}`;
    if (key === shadowKey) return;
    shadowKey = key;
    const mapCanvas = bakeBotanicalShadowMap(density, softness, angle, seed);
    gl!.activeTexture(gl!.TEXTURE0);
    gl!.bindTexture(gl!.TEXTURE_2D, shadowTex);
    gl!.texImage2D(gl!.TEXTURE_2D, 0, gl!.RGBA, gl!.RGBA, gl!.UNSIGNED_BYTE, mapCanvas);
  };

  const simLoc = (n: string) => gl!.getUniformLocation(simProg, n);
  const simU = {
    uTime: simLoc("uTime"),
    uDt: simLoc("uDt"),
    uWind: simLoc("uWind"),
    uAspect: simLoc("uAspect"),
    uPointer: simLoc("uPointer"),
    uPointerVel: simLoc("uPointerVel"),
    uRipple0: simLoc("uRipple0"),
    uRipple1: simLoc("uRipple1"),
    uRipple2: simLoc("uRipple2"),
  };

  const stLoc = (n: string) => gl!.getUniformLocation(strokeProg, n);
  const stU = {
    uShadowTex: stLoc("uShadowTex"),
    uTime: stLoc("uTime"),
    uWind: stLoc("uWind"),
    uAspect: stLoc("uAspect"),
    uMargin: stLoc("uMargin"),
    uHeightPx: stLoc("uHeightPx"),
    uLen: stLoc("uLen"),
    uWid: stLoc("uWid"),
    uAng: stLoc("uAng"),
    uSpread: stLoc("uSpread"),
    uCurve: stLoc("uCurve"),
    uBend: stLoc("uBend"),
    uSteps: stLoc("uSteps"),
    uShade: stLoc("uShade"),
    uMid: stLoc("uMid"),
    uLit: stLoc("uLit"),
    uAlpha: stLoc("uAlpha"),
    uSoft: stLoc("uSoft"),
    uTooth: stLoc("uTooth"),
    uPointer: stLoc("uPointer"),
    uPointerVel: stLoc("uPointerVel"),
    uRipple0: stLoc("uRipple0"),
    uRipple1: stLoc("uRipple1"),
    uRipple2: stLoc("uRipple2"),
  };

  const ppLoc = (n: string) => gl!.getUniformLocation(paperProg, n);
  const ppU = {
    uShadowTex: ppLoc("uShadowTex"),
    uRes: ppLoc("uRes"),
    uTime: ppLoc("uTime"),
    uWind: ppLoc("uWind"),
    uAspect: ppLoc("uAspect"),
    uEdge: ppLoc("uEdge"),
    uSeed: ppLoc("uSeed"),
    uMode: ppLoc("uMode"),
    uSun: ppLoc("uSun"),
    uLitBase: ppLoc("uLitBase"),
    uLitHigh: ppLoc("uLitHigh"),
    uLitMid: ppLoc("uLitMid"),
    uShadeBase: ppLoc("uShadeBase"),
    uShadeDeep: ppLoc("uShadeDeep"),
    uShadeMid: ppLoc("uShadeMid"),
    uBloom: ppLoc("uBloom"),
    uBloomAlpha: ppLoc("uBloomAlpha"),
    uShadowAlpha: ppLoc("uShadowAlpha"),
    uPointer: ppLoc("uPointer"),
    uPointerVel: ppLoc("uPointerVel"),
    uRipple0: ppLoc("uRipple0"),
    uRipple1: ppLoc("uRipple1"),
    uRipple2: ppLoc("uRipple2"),
  };

  let cur: 0 | 1 = 0;
  let simT: number | null = null;
  let disposed = false;

  const stepPhysics = (steps: number, p: LeafShaderParams, aspect: number, simWind: number) => {
    if (steps <= 0) return;
    gl!.useProgram(simProg);
    gl!.uniform1f(simU.uDt, SIM_DT);
    gl!.uniform1f(simU.uWind, simWind);
    gl!.uniform1f(simU.uAspect, aspect);
    gl!.uniform4f(simU.uPointer, p.pointerX, p.pointerY, p.pointerEnergy, 0);
    gl!.uniform2f(simU.uPointerVel, p.pointerVx, p.pointerVy);
    const [r0, r1, r2] = p.ripples;
    gl!.uniform4f(simU.uRipple0, r0[0], r0[1], r0[2], r0[3]);
    gl!.uniform4f(simU.uRipple1, r1[0], r1[1], r1[2], r1[3]);
    gl!.uniform4f(simU.uRipple2, r2[0], r2[1], r2[2], r2[3]);

    gl!.enable(gl!.RASTERIZER_DISCARD);
    for (let i = 0; i < steps; i++) {
      const next: 0 | 1 = cur === 0 ? 1 : 0;
      gl!.uniform1f(simU.uTime, simT!);
      gl!.bindVertexArray(simVaos[cur]);
      gl!.bindBufferBase(gl!.TRANSFORM_FEEDBACK_BUFFER, 0, stateBufs[next]);
      gl!.beginTransformFeedback(gl!.POINTS);
      gl!.drawArrays(gl!.POINTS, 0, MAX_STROKES);
      gl!.endTransformFeedback();
      gl!.bindBufferBase(gl!.TRANSFORM_FEEDBACK_BUFFER, 0, null);
      cur = next;
      simT! += SIM_DT;
    }
    gl!.disable(gl!.RASTERIZER_DISCARD);
    gl!.bindVertexArray(null);
  };

  const drawPaperPass = (p: LeafShaderParams, aspect: number, mode: 0 | 1) => {
    const pal = p.palette;
    const lb = rgbToVec3(pal.litBase);
    const lh = rgbToVec3(pal.litHigh);
    const lm = rgbToVec3(pal.litMid);
    const sb = rgbToVec3(pal.shadeBase);
    const sd = rgbToVec3(pal.shadeDeep);
    const sm = rgbToVec3(pal.shadeMid);
    const bl = rgbToVec3(pal.bloom);
    const [r0, r1, r2] = p.ripples;

    gl!.useProgram(paperProg);
    gl!.activeTexture(gl!.TEXTURE0);
    gl!.bindTexture(gl!.TEXTURE_2D, shadowTex);
    gl!.uniform1i(ppU.uShadowTex, 0);
    gl!.uniform2f(ppU.uRes, p.width, p.height);
    gl!.uniform1f(ppU.uTime, p.time);
    gl!.uniform1f(ppU.uWind, p.wind);
    gl!.uniform1f(ppU.uAspect, aspect);
    gl!.uniform1f(ppU.uEdge, edgeIndex(p.edge));
    gl!.uniform1f(ppU.uSeed, p.seed);
    gl!.uniform1f(ppU.uMode, mode);
    gl!.uniform2f(ppU.uSun, p.sunX, p.sunY);

    gl!.uniform3f(ppU.uLitBase, lb[0], lb[1], lb[2]);
    gl!.uniform3f(ppU.uLitHigh, lh[0], lh[1], lh[2]);
    gl!.uniform3f(ppU.uLitMid, lm[0], lm[1], lm[2]);
    gl!.uniform3f(ppU.uShadeBase, sb[0], sb[1], sb[2]);
    gl!.uniform3f(ppU.uShadeDeep, sd[0], sd[1], sd[2]);
    gl!.uniform3f(ppU.uShadeMid, sm[0], sm[1], sm[2]);
    gl!.uniform3f(ppU.uBloom, bl[0], bl[1], bl[2]);
    gl!.uniform1f(ppU.uBloomAlpha, pal.bloomAlpha);
    gl!.uniform1f(ppU.uShadowAlpha, pal.shadowAlpha);

    gl!.uniform4f(ppU.uPointer, p.pointerX, p.pointerY, p.pointerEnergy, 0);
    gl!.uniform2f(ppU.uPointerVel, p.pointerVx, p.pointerVy);
    gl!.uniform4f(ppU.uRipple0, r0[0], r0[1], r0[2], r0[3]);
    gl!.uniform4f(ppU.uRipple1, r1[0], r1[1], r1[2], r1[3]);
    gl!.uniform4f(ppU.uRipple2, r2[0], r2[1], r2[2], r2[3]);

    gl!.bindVertexArray(quadVao);
    gl!.drawArrays(gl!.TRIANGLES, 0, 6);
    gl!.bindVertexArray(null);
  };

  const render = (p: LeafShaderParams) => {
    if (disposed || !gl || gl.isContextLost()) return;
    if (p.width <= 0 || p.height <= 0) return;

    if (p.seed !== lastSeed) {
      lastSeed = p.seed;
      populateStrokes(p.seed);
    }
    ensureShadowMap(p.density, p.softness, p.angle, p.seed);

    const aspect = p.width / Math.max(1, p.height);
    gl.viewport(0, 0, p.width, p.height);
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);

    if (p.variant === "paper") {
      drawPaperPass(p, aspect, 0);
      return;
    }

    // Advance spring-rod wind physics (warm up on first frame so even static/paused frames look naturally wind-swept)
    const simWind = p.wind > 0 ? p.wind : 0.35;
    if (simT === null) {
      simT = p.time - 0.35;
      stepPhysics(28, p, aspect, simWind);
    } else if (p.wind > 0) {
      if (p.time - simT > 0.45 || p.time < simT) simT = p.time - SIM_DT;
      const steps = Math.min(6, Math.max(0, Math.floor((p.time - simT) / SIM_DT)));
      stepPhysics(steps, p, aspect, p.wind);
    }

    // In full-bleed hero mode, lay down a matching shaded basecoat so zero transparent gaps ever show
    if (p.edge === "bleed") {
      drawPaperPass(p, aspect, 1);
    }

    const brush = BRUSHES[p.variant];
    const pal = p.palette;
    const shade = rgbToVec3(pal.shadeBase);
    const mid = rgbToVec3(pal.litMid);
    const lit = rgbToVec3(pal.litBase);
    const [r0, r1, r2] = p.ripples;

    // Organic swatch leaves breathing margin around the rectangle so real curved blades poke past the border;
    // Bleed mode crops slightly inward so strokes cover all 4 edges solidly!
    const margin = p.edge === "organic" ? 0.072 : -0.048;

    gl.useProgram(strokeProg);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, shadowTex);
    gl.uniform1i(stU.uShadowTex, 0);
    gl.uniform1f(stU.uTime, simT ?? p.time);
    gl.uniform1f(stU.uWind, p.wind);
    gl.uniform1f(stU.uAspect, aspect);
    gl.uniform1f(stU.uMargin, margin);
    gl.uniform1f(stU.uHeightPx, p.height / (1 + 2 * Math.max(0, margin)));

    gl.uniform1f(stU.uLen, brush.len);
    gl.uniform1f(stU.uWid, brush.wid);
    gl.uniform1f(stU.uAng, brush.ang);
    gl.uniform1f(stU.uSpread, brush.spread);
    gl.uniform1f(stU.uCurve, brush.curve);
    gl.uniform1f(stU.uBend, brush.bend);
    gl.uniform1f(stU.uSteps, brush.steps);

    gl.uniform3f(stU.uShade, shade[0], shade[1], shade[2]);
    gl.uniform3f(stU.uMid, mid[0], mid[1], mid[2]);
    gl.uniform3f(stU.uLit, lit[0], lit[1], lit[2]);

    gl.uniform1f(stU.uAlpha, brush.alpha);
    gl.uniform1f(stU.uSoft, brush.soft);
    gl.uniform1f(stU.uTooth, brush.tooth);

    gl.uniform4f(stU.uPointer, p.pointerX, p.pointerY, p.pointerEnergy, 0);
    gl.uniform2f(stU.uPointerVel, p.pointerVx, p.pointerVy);
    gl.uniform4f(stU.uRipple0, r0[0], r0[1], r0[2], r0[3]);
    gl.uniform4f(stU.uRipple1, r1[0], r1[1], r1[2], r1[3]);
    gl.uniform4f(stU.uRipple2, r2[0], r2[1], r2[2], r2[3]);

    gl.bindVertexArray(drawVaos[cur]);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, (SEGS + 1) * 2, brush.count);
    gl.bindVertexArray(null);
  };

  const destroy = () => {
    if (disposed || !gl) return;
    disposed = true;
    gl.deleteTexture(shadowTex);
    gl.deleteBuffer(stripBuf);
    gl.deleteBuffer(quadBuf);
    gl.deleteBuffer(strokeBuf);
    for (const b of stateBufs) gl.deleteBuffer(b);
    for (const v of simVaos) gl.deleteVertexArray(v);
    for (const v of drawVaos) gl.deleteVertexArray(v);
    gl.deleteVertexArray(quadVao);
    gl.deleteProgram(simProg);
    gl.deleteProgram(strokeProg);
    gl.deleteProgram(paperProg);
  };

  return { kind: "webgl2", render, destroy };
}
