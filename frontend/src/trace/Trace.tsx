import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { ArrowUpRight, FileSpreadsheet, FileText, X } from "lucide-react";
import { lines, rows, scan, sources } from "./data";
import "./trace.css";

type Point = [number, number];
interface Geo {
  wires: { d: string; port: Point; key: string }[];
  flights: Point[][];
  land: Point;
}

const LIFT = 950; // page scroll and marker, before the figure lifts off
const FLIGHT = 1150; // from the page into the cell
const DWELL = 3300; // time to read the landed figure
const STEP = LIFT + FLIGHT + DWELL;
const HOLD = 9000; // after a person picks a figure, autoplay waits this long

/*
 * The hero tells one figure at a time. The page scrolls to the cited line and a marker picks
 * out the words. The figure then lifts off the paper, flies down its wire and lands in the
 * workbook cell, where it counts up. A calculated figure is made from two flights that meet.
 *
 * Positions are layout positions (offsetLeft/Top), not screen boxes, so the tilt of the whole
 * board towards the pointer never puts a wire out of line.
 */
export default function Trace() {
  const [preference] = useState(() => window.matchMedia?.("(prefers-reduced-motion: reduce)"));
  const [still, setStill] = useState(preference?.matches !== false);
  const [active, setActive] = useState(0);
  const [run, setRun] = useState(0);
  const [landed, setLanded] = useState(still);
  const [landings, setLandings] = useState(0);
  const [flying, setFlying] = useState(false);
  const [geo, setGeo] = useState<Geo | null>(null);
  const [started, setStarted] = useState(false);
  const [paused, setPaused] = useState(false);
  const [shift, setShift] = useState(0);
  const board = useRef<HTMLDivElement>(null);
  const lens = useRef<HTMLDivElement>(null);
  const view = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const cell = useRef<HTMLDivElement>(null);
  const figure = useRef<HTMLElement>(null);
  const chips = useRef<(HTMLSpanElement | null)[]>([]);
  const dialog = useRef<HTMLDialogElement>(null);
  const held = useRef(0);
  const row = rows[active]!;
  const value = useCount(row.value, landings, still || row.count === false);

  // CSS stops the engraving. Settle the current flight and its timers at the same time.
  useEffect(() => {
    if (!preference) return;
    const change = () => {
      setStill(preference.matches);
      setFlying(false);
      setLanded(preference.matches);
    };
    preference.addEventListener("change", change);
    return () => preference.removeEventListener("change", change);
  }, [preference]);

  function go(i: number) {
    setActive(i);
    setRun((r) => r + 1);
    if (!still) {
      setLanded(false);
      setFlying(false);
    }
  }

  // Autoplay begins once the board is in view, so a phone reader sees the figures change.
  useEffect(() => {
    if (still) return;
    let timer = 0;
    const begin = () => (timer = window.setTimeout(() => setStarted(true), 0));
    if (typeof IntersectionObserver === "undefined") {
      begin();
      return () => clearTimeout(timer);
    }
    const seen = new IntersectionObserver(
      ([entry]) => {
        if (!entry?.isIntersecting) return;
        seen.disconnect();
        begin();
      },
      { threshold: 0.4 },
    );
    seen.observe(board.current!);
    return () => {
      seen.disconnect();
      clearTimeout(timer);
    };
  }, [still]);

  // After a figure has landed and been read, the next one.
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (still || !started || paused || !landed) return;
    const wait = Math.max(DWELL, held.current - performance.now());
    const timer = window.setTimeout(() => {
      if (document.hidden || board.current?.closest(".covered")) return setTick((t) => t + 1);
      go((active + 1) % rows.length);
    }, wait);
    return () => clearTimeout(timer);
    // go only sets state
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, landed, paused, started, still, tick]);

  // Scroll the page so the cited line sits in the middle of the lens.
  const cited = row.from.join();
  useLayoutEffect(() => {
    const v = view.current;
    const body = inner.current;
    if (!v || !body) return;
    const targets = cited
      .split(",")
      .map((i) => body.querySelector<HTMLElement>(`[data-line="${sources[Number(i)]!.line}"]`)!);
    const top = Math.min(...targets.map((t) => t.offsetTop));
    const bottom = Math.max(...targets.map((t) => t.offsetTop + t.offsetHeight));
    const max = Math.max(0, body.scrollHeight - v.clientHeight);
    setShift(Math.min(max, Math.max(0, (top + bottom) / 2 - v.clientHeight / 2)));
  }, [cited, run]);

  const geometry = useCallback((): Geo | null => {
    const b = board.current;
    const l = lens.current;
    const c = cell.current;
    const f = figure.current;
    if (!b || !l || !c || !f) return null;
    const lensBottom = l.offsetTop + l.offsetHeight;
    const cellTop = c.offsetTop;
    const ex = c.offsetLeft + Math.min(110, c.offsetWidth * 0.26);
    const v = local(f, b);
    const land: Point = [v.x + Math.min(80, v.w / 2), v.y + v.h / 2];
    const bend = (cellTop - lensBottom) * 0.62;
    const flights: Point[][] = [];
    const wires = row.from.map((i) => {
      const word = b.querySelector<HTMLElement>(`[data-src="${i}"]`)!;
      const p = local(word, b);
      const cx = p.x + p.w / 2;
      const cy = p.y - shift + p.h / 2;
      const px = Math.min(l.offsetLeft + l.offsetWidth - 24, Math.max(l.offsetLeft + 24, cx));
      const curve = (t: number) => bezier([px, lensBottom], [px, lensBottom + bend], [ex, cellTop - bend], [ex, cellTop], t);
      flights.push([[cx, cy], [cx, cy - 30], [px, lensBottom], ...[0.2, 0.4, 0.6, 0.8, 1].map(curve), land]);
      const n = (x: number) => x.toFixed(1);
      return {
        d: `M${n(px)} ${n(lensBottom)} C${n(px)} ${n(lensBottom + bend)}, ${n(ex)} ${n(cellTop - bend)}, ${n(ex)} ${n(cellTop)}`,
        port: [px, lensBottom] as Point,
        key: `${run}-${i}`,
      };
    });
    return { wires, flights, land };
  }, [row, run, shift]);

  // Once the page has settled, launch the figure (or, without motion, just draw the wires).
  useEffect(() => {
    const timer = window.setTimeout(
      () => {
        setGeo(geometry());
        if (!still) setFlying(true);
      },
      still ? 0 : LIFT,
    );
    return () => clearTimeout(timer);
  }, [geometry, still]);
  useEffect(() => {
    const b = board.current;
    if (!b || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => setGeo(geometry()));
    watch.observe(b);
    return () => watch.disconnect();
  }, [geometry]);

  // The flight itself.
  useLayoutEffect(() => {
    if (!flying || !geo) return;
    let alive = true;
    const land = () => {
      if (!alive) return;
      setFlying(false);
      setLanded(true);
      setLandings((n) => n + 1);
    };
    const flights = geo.flights.map((points, k) => {
      const el = chips.current[k];
      if (!el || typeof el.animate !== "function") return null;
      const lengths = points.map((p, i) => (i ? Math.hypot(p[0] - points[i - 1]![0], p[1] - points[i - 1]![1]) : 0));
      const total = lengths.reduce((a, b) => a + b, 0) || 1;
      let walked = 0;
      const last = points.length - 1;
      const frames = points.map(([x, y], i) => {
        walked += lengths[i]!;
        const scale = i === 0 ? 1 : i === 1 ? 1.45 : i === last ? 0.55 : 1.3 - (0.25 * i) / last;
        const tilt = i === 0 || i === last ? 0 : k ? 6 : -6;
        return {
          offset: i === last ? 1 : walked / total,
          opacity: i === last ? 0 : 1,
          transform: `translate(${x}px, ${y}px) translate(-50%, -50%) perspective(400px) rotateX(${i === 1 ? 18 : 0}deg) rotate(${tilt}deg) scale(${scale})`,
          boxShadow:
            i === 0
              ? "0 0 0 #0000"
              : i === last
                ? "0 0 22px #ffd866"
                : "0 18px 28px -8px #021c3899, 0 0 18px #ffd86680",
        };
      });
      return el.animate(frames, { duration: FLIGHT, easing: "cubic-bezier(.6,0,.25,1)", fill: "forwards" });
    });
    const real = flights.filter((a): a is Animation => !!a);
    if (!real.length) {
      const timer = window.setTimeout(land, 0);
      return () => {
        alive = false;
        clearTimeout(timer);
      };
    }
    Promise.all(real.map((a) => a.finished))
      .then(land)
      .catch(() => {});
    return () => {
      alive = false;
      real.forEach((a) => a.cancel());
    };
  }, [flying, geo]);

  // The board leans towards the pointer, and a light follows it.
  function lean(e: React.PointerEvent<HTMLDivElement>) {
    held.current = Math.max(held.current, e.timeStamp);
    if (still || e.pointerType !== "mouse") return;
    const b = e.currentTarget;
    const r = b.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width;
    const y = (e.clientY - r.top) / r.height;
    b.style.setProperty("--tx", ((0.5 - y) * 7).toFixed(2) + "deg");
    b.style.setProperty("--ty", ((x - 0.5) * 9).toFixed(2) + "deg");
    b.style.setProperty("--lx", (x * 100).toFixed(1) + "%");
    b.style.setProperty("--ly", (y * 100).toFixed(1) + "%");
  }
  function rest(e: React.PointerEvent<HTMLDivElement>) {
    setPaused(false);
    for (const v of ["--tx", "--ty"]) e.currentTarget.style.setProperty(v, "0deg");
  }

  function pick(i: number, at: number) {
    held.current = at + HOLD;
    if (i !== active || landed) go(i);
  }
  function open(at: number) {
    held.current = at + HOLD;
    dialog.current?.showModal();
  }
  const playing = !still && !paused && started;
  const wiresOn = geo && (flying || landed);

  return (
    <div className="trace" role="group" aria-label="Figures traced from a synthetic IPO notice">
      <div
        className={`trace-board${flying ? " flying" : ""}`}
        ref={board}
        onPointerEnter={(e) => e.pointerType === "mouse" && setPaused(true)}
        onPointerMove={lean}
        onPointerLeave={rest}
      >
        <div className="sheen" aria-hidden="true" />
        <div className="lens" ref={lens} aria-hidden="true">
          <div className="lens-head">
            <span>
              <FileText size={14} /> price_band.pdf
            </span>
            <span>
              Page 1 · <b key={run}>line {row.from.map((i) => sources[i]!.line).join(" + ")}</b>
            </span>
          </div>
          <div className="lens-view" ref={view}>
            <div className="lens-page" ref={inner} style={{ transform: `translateY(${-shift}px)` }}>
              {lines.map((l) => (
                <Line
                  key={l.n}
                  n={l.n}
                  text={l.text}
                  on={row.from.some((i) => sources[i]!.line === l.n)}
                  lit={row.from}
                  run={run}
                  onPick={pick}
                />
              ))}
            </div>
          </div>
        </div>

        <svg className="wires" aria-hidden="true">
          <defs>
            <filter id="trace-glow" x="-50%" y="-50%" width="200%" height="200%">
              <feGaussianBlur stdDeviation="3" result="b" />
              <feMerge>
                <feMergeNode in="b" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          {wiresOn &&
            geo.wires.map((w) => (
              <g key={w.key}>
                <path
                  className="wire"
                  d={w.d}
                  pathLength={1}
                  filter="url(#trace-glow)"
                  style={{ animationDuration: still ? "0s" : FLIGHT * 0.8 + "ms" }}
                />
                <circle className="port" cx={w.port[0]} cy={w.port[1]} r={4.5} />
                {landed && !still && (
                  <circle className="spark" r={3.4}>
                    <animateMotion dur="1.5s" repeatCount="indefinite" path={w.d} />
                  </circle>
                )}
              </g>
            ))}
        </svg>

        <div className={`cell${landed ? " landed" : ""}`} ref={cell}>
          {landed && !still && <i className="flash" key={landings} />}
          <div className="cell-head">
            <span aria-hidden="true">
              <FileSpreadsheet size={14} /> IPO_Working.xlsx
            </span>
            <button type="button" className="cell-source" onClick={(e) => open(e.timeStamp)} aria-haspopup="dialog">
              View source ↗
            </button>
          </div>
          <div className="cell-body" key={run} aria-hidden="true">
            <small>{row.label}</small>
            <strong ref={figure}>{landed ? value : row.value}</strong>
            {row.formula ? (
              <p className="formula">
                1 − <mark>21.00</mark> ÷ <mark>30.00</mark> <span>· calculated in code from two citations</span>
              </p>
            ) : (
              <p>
                {row.detail} · <span>line {sources[row.from[0]!]!.line}</span>
              </p>
            )}
          </div>
        </div>

        {flying &&
          geo &&
          row.from.map((i, k) => (
            <span
              key={`${run}-${i}`}
              className="chip"
              aria-hidden="true"
              ref={(el) => {
                chips.current[k] = el;
              }}
            >
              {sources[i]!.phrase}
            </span>
          ))}
        {landed && !still && geo && (
          <span className="ripple" key={landings} style={{ left: geo.land[0], top: geo.land[1] }} aria-hidden="true" />
        )}

        <div className="steps" role="group" aria-label="Choose a figure">
          {rows.map((r, i) => (
            <button
              type="button"
              key={r.label}
              aria-label={`${r.label} ${r.value}`}
              aria-pressed={i === active}
              title={r.label}
              className={i === active ? (playing ? "on run" : "on") : i < active ? "done" : undefined}
              style={{ "--step": STEP + "ms" } as CSSProperties}
              onClick={(e) => pick(i, e.timeStamp)}
            >
              <i key={i === active ? run : undefined} />
            </button>
          ))}
          <span className="count" aria-hidden="true">
            {String(active + 1).padStart(2, "0")} / {String(rows.length).padStart(2, "0")}
          </span>
        </div>
      </div>

      <div className="trace-foot visually-hidden">
        <div className="trace-reading" aria-live="polite" aria-atomic="true">
          <span>{row.label}</span> <strong>{row.value}</strong>{" "}
          <small>
            {row.formula ? `Calculated: ${row.formula}` : `Page 1, line ${sources[row.from[0]!]!.line}`}
          </small>
        </div>
      </div>

      <dialog
        className="source-dialog"
        ref={dialog}
        aria-labelledby="source-title"
        onClick={(e) => {
          if (e.target === e.currentTarget) dialog.current?.close();
        }}
      >
        <div>
          <button
            type="button"
            className="close-source"
            aria-label="Close source"
            onClick={() => dialog.current?.close()}
          >
            <X />
          </button>
          <p className="eyeline">
            Synthetic example · Page 1, {row.from.length > 1 ? "lines" : "line"}{" "}
            {row.from.map((i) => sources[i]!.line).join(" and ")}
          </p>
          <h2 id="source-title">Example Optics Limited</h2>
          <p>
            {row.label} · <strong>{row.value}</strong> {row.detail}
            {row.formula && <> ({row.formula})</>}
          </p>
          <div className="scan-proof">
            <img
              loading="lazy"
              src="/examples/notice.png"
              alt="Original scanned notice with the selected reading highlighted"
              width={scan.width}
              height={scan.height}
            />
            {row.from.map((i) => (
              <span
                key={`${run}-${i}`}
                style={{
                  top: (sources[i]!.scan.top / scan.height) * 100 + "%",
                  width: sources[i]!.scan.width + "%",
                }}
              />
            ))}
          </div>
          {row.from.map((i) => (
            <blockquote key={i}>
              <mark>{sources[i]!.quote}</mark>
            </blockquote>
          ))}
          <a className="action" href="/examples/price-band.pdf" target="_blank" rel="noopener">
            Open original PDF <ArrowUpRight size={18} />
          </a>
        </div>
      </dialog>
    </div>
  );
}

/** Layout position of `el` inside `root`, ignoring transforms. */
function local(el: HTMLElement, root: HTMLElement) {
  let x = 0;
  let y = 0;
  let node: HTMLElement | null = el;
  while (node && node !== root) {
    x += node.offsetLeft;
    y += node.offsetTop;
    node = node.offsetParent as HTMLElement | null;
  }
  return { x, y, w: el.offsetWidth, h: el.offsetHeight };
}

function bezier(a: Point, b: Point, c: Point, d: Point, t: number): Point {
  const u = 1 - t;
  return [0, 1].map(
    (k) => u * u * u * a[k]! + 3 * u * u * t * b[k]! + 3 * u * t * t * c[k]! + t * t * t * d[k]!,
  ) as Point;
}

/** Counts every number in `text` up from zero, keeping its decimals. */
function useCount(text: string, run: number, off: boolean) {
  const [out, setOut] = useState(text);
  useEffect(() => {
    const parts = text.split(/(\d[\d,]*(?:\.\d+)?)/);
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = off ? 1 : Math.min(1, Math.max(0, (now - start) / 700));
      const e = 1 - Math.pow(1 - t, 3);
      setOut(
        parts
          .map((p, k) => {
            if (k % 2 === 0 || t === 1) return p;
            const places = p.split(".")[1]?.length ?? 0;
            return (Number(p.replace(/,/g, "")) * e).toFixed(places);
          })
          .join(""),
      );
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [text, run, off]);
  return off ? text : out;
}

function Line({
  n,
  text,
  on,
  lit,
  run,
  onPick,
}: {
  n: number;
  text: string;
  on: boolean;
  lit: readonly number[];
  run: number;
  onPick(i: number, at: number): void;
}) {
  return (
    <div className={on ? "line on" : "line"} data-line={n}>
      <span className="ln">{n}</span>
      <span>
        {text.split(/(\{\d\}|■)/).map((part, k) => {
          if (part === "■") return <i key={k} className="redact" />;
          const m = /^\{(\d)\}$/.exec(part);
          if (!m) return part;
          const i = Number(m[1]);
          const hit = lit.includes(i);
          return (
            <b
              key={hit ? `${k}-${run}` : k}
              data-src={i}
              className={hit ? "src lit" : "src"}
              onPointerEnter={(e) => e.pointerType === "mouse" && !hit && onPick(i, e.timeStamp)}
            >
              {sources[i]!.phrase}
            </b>
          );
        })}
      </span>
    </div>
  );
}
