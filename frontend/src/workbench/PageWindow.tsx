import { useState, type CSSProperties } from "react";
import { api, type EvidenceRead } from "../api";

const DPI = 130;

/**
 * A window onto the source page around a piece of evidence, so the reader sees the words
 * either side of it instead of a tight crop. The cited words carry a highlight box.
 * Positions come from the page image itself: at DPI d, a page of W points is W·d/72 pixels.
 */
export default function PageWindow({ evidence }: { evidence: EvidenceRead }) {
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const [failed, setFailed] = useState(false);
  const src = api.pageImageUrl(evidence.document_id, evidence.page_number, DPI);

  if (failed)
    return (
      <div className="ev-crop">
        <img src={api.evidenceCropUrl(evidence.id)} alt={`Source region on page ${evidence.page_number}`} />
      </div>
    );

  // Until the page image has loaded we do not know its size: show the crop meanwhile and
  // load the page out of sight.
  if (!size)
    return (
      <div className="ev-crop">
        <img src={api.evidenceCropUrl(evidence.id)} alt={`Source region on page ${evidence.page_number}`} />
        <img
          className="page-probe"
          src={src}
          alt=""
          aria-hidden="true"
          onLoad={(e) => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
          onError={() => setFailed(true)}
        />
      </div>
    );

  const pageW = (size.w * 72) / DPI;
  const pageH = (size.h * 72) / DPI;
  const [x0, y0, x1, y1] = evidence.bbox;
  const bw = x1 - x0;
  const bh = y1 - y0;
  // Wide enough for the words either side, tight enough to stay readable in a small card.
  // About half a line of text either side, so a short figure shows the words around it.
  const winW = Math.min(pageW, Math.max(250, bw + 200));
  const winH = Math.min(pageH, Math.max(40, bh * 3.4));
  const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
  const wx = clamp((x0 + x1) / 2 - winW / 2, 0, pageW - winW);
  const wy = clamp((y0 + y1) / 2 - winH / 2, 0, pageH - winH);
  const pct = (v: number) => `${v * 100}%`;
  const frame: CSSProperties = { aspectRatio: `${winW} / ${winH}` };
  const page: CSSProperties = {
    width: pct(pageW / winW),
    left: pct(-wx / winW),
    top: pct(-wy / winH),
  };
  const mark: CSSProperties = {
    left: pct((x0 - wx) / winW),
    top: pct((y0 - wy) / winH),
    width: pct(bw / winW),
    height: pct(bh / winH),
  };
  return (
    <div className="page-window" style={frame}>
      <img src={src} alt={`Source on page ${evidence.page_number}: ${evidence.text}`} style={page} />
      <span className="page-window-mark" style={mark} aria-hidden="true" />
    </div>
  );
}
