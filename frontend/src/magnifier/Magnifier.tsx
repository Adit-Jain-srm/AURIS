import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";
import { ArrowDown, ArrowUp, ArrowUpRight, X } from "lucide-react";
import Notice from "./Notice";
import { firstLine, readings, scan, sheet, step, valueX } from "./page";
import "./magnifier.css";

const last = readings.length - 1;
const bound = (value: number) => Math.max(0, Math.min(last, value));

export default function Magnifier() {
  const [index, setIndex] = useState(0);
  const [offset, setOffset] = useState<number | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const drag = useRef<{ start: number; pitch: number; index: number } | null>(null);
  const paper = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const fact = readings[index]!;
  const y = firstLine + (offset ?? index) * step;

  function move(e: PointerEvent<HTMLDivElement>) {
    if (!drag.current || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
    const raw = drag.current.index + (e.clientY - drag.current.start) / drag.current.pitch;
    const stop = bound(raw);
    setOffset(stop + Math.tanh(raw - stop) * 0.24);
    setIndex(Math.round(stop));
  }
  function start(e: PointerEvent<HTMLDivElement>) {
    if (!e.isPrimary || e.button !== 0 || !paper.current) return;
    drag.current = { start: e.clientY, pitch: (paper.current.offsetHeight * step) / sheet.height, index };
    e.currentTarget.setPointerCapture(e.pointerId);
    setOffset(index);
  }
  function end() {
    drag.current = null;
    setOffset(null);
  }
  function key(e: KeyboardEvent) {
    const targets: Record<string, number> = {
      ArrowDown: index + 1,
      ArrowRight: index + 1,
      ArrowUp: index - 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: last,
    };
    const next = targets[e.key];
    if (next === undefined) return;
    e.preventDefault();
    setIndex(bound(next));
  }

  return (
    <div
      className="instrument"
      role="group"
      aria-label="Inspect a synthetic IPO notice"
      data-inspecting={inspecting || undefined}
      onFocus={() => setInspecting(true)}
      onPointerDown={() => setInspecting(true)}
    >
      <div className="paper-pose">
        <div className="paper-stack" ref={paper} style={{ aspectRatio: sheet.width / sheet.height }}>
          <div className="backing" />
          <div className="sheet sheet-back" />
          <div className="sheet sheet-mid" />
          <div className="sheet sheet-face">
            <Notice selected={index} />
            {readings.map((reading, row) => (
              <button
                key={reading.label}
                className="print-row"
                aria-label={`Inspect ${reading.label}`}
                aria-pressed={index === row}
                onClick={() => setIndex(row)}
                style={{
                  top: `${((firstLine + (row - 0.5) * step) / sheet.height) * 100}%`,
                  height: `${(step / sheet.height) * 100}%`,
                }}
              />
            ))}
          </div>
          <div
            role="slider"
            aria-label="Magnified reading"
            title="Drag up or down, or use the arrow keys"
            aria-orientation="vertical"
            aria-valuemin={1}
            aria-valuemax={readings.length}
            aria-valuenow={index + 1}
            aria-valuetext={fact.label + " " + fact.value}
            tabIndex={0}
            className={`lens${offset === null ? "" : " dragging"}`}
            onKeyDown={key}
            onPointerDown={start}
            onPointerMove={move}
            onLostPointerCapture={end}
            onPointerCancel={end}
            onPointerUp={end}
            style={
              {
                "--position": `${((y - firstLine) / sheet.lens) * 100}%`,
                "--zoom-position": `${(-y / sheet.height) * 100}%`,
                "--value-x": `${(valueX / sheet.width) * 100}%`,
                "--grip-angle": `${52 - (offset ?? index) * 3}deg`,
                "--print-width": `${(sheet.width / sheet.lens) * 100}%`,
                width: `${(sheet.lens / sheet.width) * 100}%`,
                left: "var(--value-x)",
                top: `${(firstLine / sheet.height) * 100}%`,
              } as CSSProperties
            }
          >
            <span className="lens-handle" aria-hidden="true" />
            <span className="lens-bezel" aria-hidden="true" />
            <div className="optic">
              <div className="zoom-page">
                <Notice selected={index} />
              </div>
              <div className="glass-light" />
            </div>
          </div>
        </div>
      </div>
      <aside className="reading-slip">
        <div className="slip-row">
          <img className="slip-icon" src="/auris.svg" width="28" height="33" alt="" />
          <div className="slip-result" aria-live="polite" aria-atomic="true">
            <span>{fact.label}</span>
            <strong key={index}>{fact.value}</strong>
          </div>
          <div className="slip-nav">
            <button aria-label="Previous reading" onClick={() => setIndex((index + last) % readings.length)}>
              <ArrowUp size={16} />
            </button>
            <button aria-label="Next reading" onClick={() => setIndex((index + 1) % readings.length)}>
              <ArrowDown size={16} />
            </button>
          </div>
        </div>
        <button className="source-link" onClick={() => dialog.current?.showModal()} aria-haspopup="dialog">
          <span>View source · p. 1</span>
          <ArrowUpRight size={16} />
        </button>
      </aside>
      <dialog
        className="source-dialog"
        ref={dialog}
        aria-labelledby="source-title"
        onClick={(e) => {
          if (e.target === e.currentTarget) dialog.current?.close();
        }}
      >
        <div>
          <button className="close-source" aria-label="Close source" onClick={() => dialog.current?.close()}>
            <X />
          </button>
          <p className="eyeline">Synthetic example · Page 1</p>
          <h2 id="source-title">Example Optics Limited</h2>
          <p>
            {fact.label} · <strong>{fact.value}</strong> {fact.detail}
          </p>
          <div className="scan-proof">
            <img
              loading="lazy"
              src="/examples/notice.png"
              alt="Original scanned notice with the selected reading highlighted"
              width={scan.width}
              height={scan.height}
            />
            <span
              key={index}
              style={{ top: (fact.scan.top / scan.height) * 100 + "%", width: fact.scan.width + "%" }}
            />
          </div>
          <blockquote>
            <mark>{fact.quote}</mark>
          </blockquote>
          <a className="action" href="/examples/price-band.pdf" target="_blank" rel="noopener">
            Open original PDF <ArrowUpRight size={18} />
          </a>
        </div>
      </dialog>
    </div>
  );
}
