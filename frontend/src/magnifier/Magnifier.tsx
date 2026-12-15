import { useEffect, useRef, useState } from "react";
import { buildSamplePage, PAGE_H, PAGE_W, type Fact } from "./page";
import "./magnifier.css";

/*
 * A magnifying glass over an offer document, rendered in real time with WebGL.
 *
 * One fragment shader draws everything, per pixel:
 *  - the page: paper with fine grain and a soft fall of light; an orange box marks the fact
 *    being read;
 *  - the lens: true magnification with the slight pincushion stretch of a convex lens, colour
 *    fringes towards the rim, a thick glass edge that bends light harder, a soft window
 *    reflection and a sharp glint;
 *  - a polished metal rim, lit from the upper left, and a black handle with a metal collar;
 *  - the shadow the magnifier casts on the paper, with the bright spot a real lens focuses into
 *    the middle of it.
 * The glass tours the facts on the page, stopping at each while a citation card shows where the
 * fact came from; hovering takes over and the glass follows the pointer.
 */

const VERT = `
attribute vec2 p;
void main(){ gl_Position = vec4(p, 0.0, 1.0); }
`;

const FRAG = `
precision highp float;
uniform sampler2D uPage;
uniform vec2 uRes;        // canvas, device pixels
uniform vec4 uPageRect;   // page in canvas pixels, top-down: x0, y0, x1, y1
uniform vec2 uLens;       // lens centre, canvas pixels, top-down
uniform float uR;         // lens radius, pixels
uniform float uMag;       // magnification
uniform vec4 uHi;         // highlighted fact, page uv: x0, y0, x1, y1
uniform float uHiAmt;     // 0..1
uniform vec2 uHandle;     // handle direction (unit, screen space)

float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}
float sdCapsule(vec2 p, vec2 a, vec2 b, float r){
  vec2 pa = p - a, ba = b - a;
  float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
  return length(pa - ba * h) - r;
}

/* The paper at canvas pixel q: rgb premultiplied, a = 1 on the page. */
vec4 paper(vec2 q){
  vec2 size = uPageRect.zw - uPageRect.xy;
  vec2 uv = (q - uPageRect.xy) / size;
  if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0) return vec4(0.0);
  vec3 c = texture2D(uPage, uv).rgb;
  // the fact being read: a warm wash and a crisp orange box, printed on the paper
  if (uHiAmt > 0.001) {
    vec2 px = vec2(${PAGE_W.toFixed(1)}, ${PAGE_H.toFixed(1)});
    vec2 a = (uv - uHi.xy) * px, b = (uHi.zw - uv) * px;
    float inside = step(0.0, min(min(a.x, a.y), min(b.x, b.y)));
    float edge = min(min(a.x, a.y), min(b.x, b.y));
    float border = inside * (1.0 - smoothstep(2.5, 4.0, edge));
    c = mix(c, c * vec3(1.0, 0.84, 0.74), inside * 0.85 * uHiAmt);
    c = mix(c, vec3(0.91, 0.33, 0.13), border * uHiAmt);
  }
  // paper: fibre grain, and light falling from the upper left
  float grain = noise(uv * vec2(820.0, 1160.0)) * 0.6 + noise(uv * vec2(170.0, 240.0)) * 0.4;
  c *= 0.975 + 0.04 * grain;
  c *= 1.015 - 0.05 * (uv.x * 0.45 + uv.y * 0.55);
  // the cut edge of the sheet, a hair darker
  float e = min(min(uv.x, 1.0 - uv.x) * size.x, min(uv.y, 1.0 - uv.y) * size.y);
  c *= 0.93 + 0.07 * smoothstep(0.0, 2.5, e);
  return vec4(c, 1.0);
}

void main(){
  vec2 p = vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y);
  float R = uR;
  vec2 L = uLens;
  vec2 v = p - L;
  float d = length(v);
  vec2 toLight = normalize(vec2(-0.6, -0.8));   // the light is up and to the left
  vec2 shadowOff = vec2(0.26, 0.36) * R;        // so shadows fall down and to the right

  vec4 col = paper(p);

  // shadows on the paper: the rim and handle block light; the glass lets most through and
  // focuses it into a bright spot
  float sd = length(p - (L + shadowOff));
  float disc = 1.0 - smoothstep(R * 0.92, R * 1.32, sd);
  float ring = disc * (0.18 + 0.82 * smoothstep(R * 0.62, R * 1.02, sd));
  vec2 hA = L + uHandle * R * 1.06, hB = L + uHandle * R * 2.45;
  float hs = sdCapsule(p, hA + shadowOff * 1.35, hB + shadowOff * 1.9, R * 0.16);
  float handleShadow = 1.0 - smoothstep(-R * 0.08, R * 0.34, hs);
  float caustic = exp(-pow(length(p - (L + shadowOff * 0.8)) / (R * 0.12), 2.0));
  if (col.a > 0.0) {
    col.rgb *= 1.0 - 0.34 * ring - 0.3 * handleShadow;
    col.rgb += vec3(1.0, 0.94, 0.82) * caustic * 0.2;
  } else {
    float sa = 0.09 * ring + 0.08 * handleShadow; // lighter where it falls off the page
    col = vec4(0.0, 0.0, 0.0, sa);
  }

  // the handle: black, round in section, a metal collar where it meets the rim
  float hsd = sdCapsule(p, hA, hB, R * 0.15);
  if (hsd < 1.5) {
    vec2 ab = hB - hA;
    float t = clamp(dot(p - hA, ab) / dot(ab, ab), 0.0, 1.0);
    vec2 n = normalize(vec2(-ab.y, ab.x));
    float across = clamp(dot(p - (hA + ab * t), n) / (R * 0.15), -1.0, 1.0);
    float facing = sqrt(max(1.0 - across * across, 0.0));
    vec3 nrm = vec3(n * across, facing);
    vec3 Ld = normalize(vec3(toLight, 0.9));
    float diff = max(dot(nrm, Ld), 0.0);
    float spec = pow(max(dot(reflect(-Ld, nrm), vec3(0.0, 0.0, 1.0)), 0.0), 40.0);
    vec3 body = vec3(0.045, 0.04, 0.038) + vec3(0.16, 0.15, 0.14) * diff + vec3(0.55) * spec;
    float collar = 1.0 - smoothstep(0.14, 0.16, t);
    float groove = smoothstep(0.0, 0.02, abs(t - 0.07)) * 0.25 + 0.75;
    vec3 metal = (vec3(0.30, 0.27, 0.25) + vec3(0.55, 0.5, 0.46) * diff + vec3(1.0) * spec * 1.2) * groove;
    vec3 hc = mix(body, metal, collar);
    float a = 1.0 - smoothstep(-0.8, 0.8, hsd);
    col = mix(col, vec4(hc, 1.0), a);
  }

  // the rim: a polished metal ring with a bevel, catching the light on the upper left
  float rimOut = R * 1.085;
  if (d < rimOut + 1.5) {
    vec2 nn = d > 0.0 ? v / d : vec2(0.0);
    float rr = clamp((d - R) / (rimOut - R), 0.0, 1.0);
    float bevel = sin(rr * 3.14159);
    float lit = max(dot(nn, toLight), 0.0);
    float back = max(dot(nn, -toLight), 0.0);
    vec3 metal = vec3(0.075, 0.068, 0.064)
      + vec3(1.0, 0.97, 0.92) * pow(lit, 7.0) * 0.95 * bevel
      + vec3(0.55, 0.5, 0.46) * 0.16 * bevel
      + vec3(0.9, 0.62, 0.45) * pow(back, 10.0) * 0.28 * bevel;
    // two hairlines of light along the inner and outer lips
    metal += vec3(0.8) * (exp(-pow((d - R - 1.2) / 0.9, 2.0)) * 0.35 + exp(-pow((d - rimOut + 1.2) / 0.9, 2.0)) * 0.25);
    float ringA = smoothstep(R - 0.8, R + 0.8, d) * (1.0 - smoothstep(rimOut - 0.8, rimOut + 0.8, d));
    col = mix(col, vec4(metal, 1.0), ringA);
  }

  // the glass
  if (d < R + 1.0) {
    float dn = d / R;
    // magnify, stretching slightly towards the rim like a real convex lens, and bending harder
    // through the thick edge of the glass
    float f = (1.0 / uMag) * (1.0 - 0.2 * dn * dn) * (1.0 + 1.1 * pow(smoothstep(0.84, 1.0, dn), 2.0));
    float ca = 0.02 * dn * dn + 0.03 * smoothstep(0.84, 1.0, dn);
    vec4 cr = paper(L + v * f * (1.0 + ca));
    vec4 cg = paper(L + v * f);
    vec4 cb = paper(L + v * f * (1.0 - ca));
    vec3 g = vec3(cr.r, cg.g, cb.b) * 1.035;  // a lens gathers light: a touch brighter
    float ga = cg.a;
    // the thick edge: darker, with an inner reflection on the side away from the light
    float edge = smoothstep(0.8, 1.0, dn);
    g *= 1.0 - 0.32 * edge;
    vec2 nn = d > 0.0 ? v / d : vec2(0.0);
    float inner = edge * pow(max(dot(nn, -toLight), 0.0), 3.0);
    // reflections: a soft window on the upper left, a sharp glint, a faint glow opposite
    vec2 h = v / R;
    vec2 w = (h - vec2(-0.34, -0.42)) * mat2(0.8, -0.6, 0.6, 0.8);
    float window = exp(-pow(length(w * vec2(1.0, 2.1)) / 0.36, 2.0)) * smoothstep(0.98, 0.7, dn);
    float glint = exp(-pow(length(h - vec2(-0.5, -0.52)) / 0.06, 2.0));
    float spec = window * 0.32 + glint * 0.9 + inner * 0.3;
    g += vec3(1.0, 0.99, 0.97) * spec;
    float a = max(ga, clamp(spec + 0.06, 0.0, 1.0));
    vec3 premult = ga > 0.0 ? g : vec3(1.0) * spec;
    float inA = 1.0 - smoothstep(R - 0.8, R + 0.8, d);
    col = mix(col, vec4(premult, a), inA);
  }

  gl_FragColor = col;
}
`;

/** Where the page sits inside the canvas (fractions of the canvas), leaving room for the handle. */
const PAGE_BOX = { x: 0.06, y: 0.05, h: 0.86 };
const MAG = 2.15;
const MOVE_S = 1.7;
const DWELL_S = 2.8;

type Phase = { from: [number, number]; to: [number, number]; start: number; fact: number };

const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

function compile(gl: WebGLRenderingContext, type: number, src: string) {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, src);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    console.warn("Magnifier shader:", gl.getShaderInfoLog(shader));
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

export default function Magnifier({ className = "" }: { className?: string }) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [card, setCard] = useState<{ fact: Fact; x: number; y: number } | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const box = wrap.current;
    if (!canvas || !box) return;
    const page = buildSamplePage();
    if (!page) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

    const gl = canvas.getContext?.("webgl", { antialias: true, alpha: true, premultipliedAlpha: true }) ?? null;
    if (!gl) return;
    const vs = compile(gl, gl.VERTEX_SHADER, VERT);
    const fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
    const prog = gl.createProgram();
    if (!vs || !fs || !prog) return;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return;
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, "p");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    // the page as a power-of-two texture with mipmaps, so it stays crisp at every scale
    const pot = document.createElement("canvas");
    pot.width = 2048;
    pot.height = 2048;
    const pctx = pot.getContext("2d");
    if (!pctx) return;
    pctx.imageSmoothingQuality = "high";
    pctx.drawImage(page.canvas, 0, 0, 2048, 2048);
    const tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, pot);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const ext = gl.getExtension("EXT_texture_filter_anisotropic");
    if (ext) gl.texParameterf(gl.TEXTURE_2D, ext.TEXTURE_MAX_ANISOTROPY_EXT, 8);

    const u = (name: string) => gl.getUniformLocation(prog, name);
    const U = {
      res: u("uRes"),
      pageRect: u("uPageRect"),
      lens: u("uLens"),
      r: u("uR"),
      mag: u("uMag"),
      hi: u("uHi"),
      hiAmt: u("uHiAmt"),
      handle: u("uHandle"),
    };
    gl.uniform1i(u("uPage"), 0);
    gl.uniform1f(U.mag, MAG);
    gl.uniform2f(U.handle, 0.6, 0.8);

    // geometry, in device pixels
    let W = 1;
    let H = 1;
    let rect = [0, 0, 1, 1];
    let cssScale = 1; // device px per CSS px
    let lensR = 1; // lens radius, device px
    const layout = () => {
      cssScale = Math.min(window.devicePixelRatio || 1, 2);
      W = Math.max(1, Math.round(canvas.clientWidth * cssScale));
      H = Math.max(1, Math.round(canvas.clientHeight * cssScale));
      canvas.width = W;
      canvas.height = H;
      gl.viewport(0, 0, W, H);
      const ph = H * PAGE_BOX.h;
      const pw = ph * (PAGE_W / PAGE_H);
      const x0 = W * PAGE_BOX.x;
      const y0 = H * PAGE_BOX.y;
      rect = [x0, y0, x0 + pw, y0 + ph];
      gl.uniform2f(U.res, W, H);
      gl.uniform4f(U.pageRect, rect[0]!, rect[1]!, rect[2]!, rect[3]!);
      lensR = pw * 0.2;
      gl.uniform1f(U.r, lensR);
    };
    // positions are kept as fractions of the canvas, so a resize never strands the lens
    const factCentre = (f: Fact): [number, number] => {
      const [x0, y0, x1, y1] = f.rect;
      const [rx0, ry0, rx1, ry1] = rect as [number, number, number, number];
      return [
        (rx0 + ((x0 + x1) / 2 / PAGE_W) * (rx1 - rx0)) / W,
        (ry0 + ((y0 + y1) / 2 / PAGE_H) * (ry1 - ry0)) / H,
      ];
    };

    // the tour
    const facts = page.facts;
    let lens: [number, number] = [0, 0];
    let phase: Phase | null = null;
    let hover: [number, number] | null = null;
    let shown = -1;
    const start = performance.now();
    const MIDDLE = -1; // a stop at the middle of the page, with nothing highlighted
    let resume = 0; // the fact the tour goes on to after returning to the middle
    const pageMiddle = (): [number, number] => {
      const [rx0, ry0, rx1, ry1] = rect as [number, number, number, number];
      return [(rx0 + rx1) / 2 / W, (ry0 + ry1) / 2 / H];
    };
    const begin = (fact: number, now: number) => {
      const target = fact === MIDDLE ? pageMiddle() : factCentre(facts[fact]!);
      phase = { from: [...lens] as [number, number], to: target, start: now, fact };
    };
    // the whole glass and its handle always stay inside the canvas: never cut off at an edge
    const clamp = ([x, y]: [number, number]): [number, number] => {
      const minX = (lensR * 1.12) / W;
      const maxX = (W - lensR * 1.72) / W; // the handle reaches down and to the right
      const minY = (lensR * 1.12) / H;
      const maxY = (H - lensR * 2.2) / H;
      return [Math.min(maxX, Math.max(minX, x)), Math.min(maxY, Math.max(minY, y))];
    };
    // is a point (canvas fractions) on the page, with a small margin?
    const onPage = ([x, y]: [number, number]) => {
      const [rx0, ry0, rx1, ry1] = rect as [number, number, number, number];
      const m = 0.01;
      return x >= rx0 / W - m && x <= rx1 / W + m && y >= ry0 / H - m && y <= ry1 / H + m;
    };

    const draw = (now: number) => {
      const t = (now - start) / 1000;
      let hiAmt = 0;
      let factIdx = -1;
      if (hover) {
        lens = [lens[0] + (hover[0] - lens[0]) * 0.18, lens[1] + (hover[1] - lens[1]) * 0.18];
      } else if (phase) {
        const k = (now - phase.start) / 1000;
        if (k < MOVE_S) {
          const e = ease(k / MOVE_S);
          lens = [phase.from[0] + (phase.to[0] - phase.from[0]) * e, phase.from[1] + (phase.to[1] - phase.from[1]) * e];
        } else {
          lens = [...phase.to];
          const dwell = k - MOVE_S;
          hiAmt = Math.min(1, dwell / 0.35) * Math.min(1, Math.max(0, (DWELL_S - dwell) / 0.35));
          if (phase.fact === MIDDLE) {
            hiAmt = 0;
            if (dwell > 0.7) begin(resume, now); // back in the middle: carry on with the tour
          } else {
            factIdx = phase.fact;
            if (dwell > DWELL_S) begin((phase.fact + 1) % facts.length, now);
          }
        }
      }
      // a hand holds it: the faintest drift
      lens = clamp(lens);
      const sway: [number, number] = reduce ? [0, 0] : [Math.sin(t * 0.9) * 1.6 * cssScale, Math.cos(t * 0.7) * 1.4 * cssScale];
      gl.uniform2f(U.lens, lens[0] * W + sway[0], lens[1] * H + sway[1]);
      const f = facts[factIdx];
      if (f) {
        gl.uniform4f(U.hi, f.rect[0] / PAGE_W, f.rect[1] / PAGE_H, f.rect[2] / PAGE_W, f.rect[3] / PAGE_H);
      }
      gl.uniform1f(U.hiAmt, hiAmt);
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      // the citation card follows the fact being read
      const want = hiAmt > 0.5 ? factIdx : -1;
      if (want !== shown) {
        shown = want;
        const fact = facts[want];
        if (fact) {
          const [cx, cy] = factCentre(fact);
          setCard({ fact, x: cx, y: cy });
        } else {
          setCard(null);
        }
      }
    };

    layout();
    lens = factCentre(facts[0]!);
    lens = [lens[0] - 0.15, lens[1] + 0.12];
    begin(0, start);

    let raf = 0;
    let visible = true;
    const loop = (now: number) => {
      draw(now);
      if (visible && !reduce) raf = requestAnimationFrame(loop);
    };
    if (reduce) {
      lens = factCentre(facts[0]!);
      phase = { from: lens, to: lens, start: start - MOVE_S * 1000 - 600, fact: 0 };
      draw(start);
    } else {
      raf = requestAnimationFrame(loop);
    }

    // Over the page the glass is the pointer. Off the page the pointer is a normal arrow again
    // and the glass glides back to the middle of the page, then carries on with its tour.
    const release = () => {
      if (!hover) return;
      hover = null;
      canvas.style.cursor = "default";
      resume = shown >= 0 ? shown : 0;
      begin(MIDDLE, performance.now());
    };
    const onMove = (e: PointerEvent) => {
      const b = canvas.getBoundingClientRect();
      const at: [number, number] = [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height];
      if (onPage(at)) {
        hover = at;
        canvas.style.cursor = "none";
      } else {
        release();
      }
      if (reduce) draw(performance.now());
    };
    const onLeave = () => release();
    box.addEventListener("pointermove", onMove);
    box.addEventListener("pointerleave", onLeave);
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => {
      layout();
      if (reduce) draw(performance.now());
    });
    ro?.observe(canvas);
    const io =
      typeof IntersectionObserver === "undefined"
        ? null
        : new IntersectionObserver(([entry]) => {
            const was = visible;
            visible = entry?.isIntersecting ?? true;
            if (visible && !was && !reduce) raf = requestAnimationFrame(loop);
          });
    io?.observe(canvas);

    return () => {
      cancelAnimationFrame(raf);
      ro?.disconnect();
      io?.disconnect();
      box.removeEventListener("pointermove", onMove);
      box.removeEventListener("pointerleave", onLeave);
      gl.deleteTexture(tex);
      gl.deleteBuffer(buf);
      gl.deleteProgram(prog);
    };
  }, []);

  return (
    <div ref={wrap} className={`mg ${className}`.trim()}>
      <div className="mg-tilt">
        <span className="mg-sheet mg-sheet-3" aria-hidden="true" />
        <span className="mg-sheet mg-sheet-2" aria-hidden="true" />
        <span className="mg-sheet mg-sheet-1" aria-hidden="true" />
        <canvas
          ref={canvasRef}
          className="mg-canvas"
          role="img"
          aria-label="A magnifying glass moving over a page of an offer document, stopping on each fact it reads and showing where it came from"
        />
        {card && (
          <div
            className="mg-card"
            style={{ left: `${card.x * 100}%`, top: `${card.y * 100}%` }}
            aria-live="polite"
          >
            <span className="mg-card-source">{card.fact.source}</span>
            <span className="mg-card-label">{card.fact.label}</span>
            <strong className="mg-card-value">{card.fact.value}</strong>
            {card.fact.check && <span className="mg-card-check">{card.fact.check}</span>}
          </div>
        )}
      </div>
    </div>
  );
}

