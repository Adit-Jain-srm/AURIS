import { useId } from "react";
import { firstLine, readings, sheet, step, valueX } from "./page";

// A typeset excerpt. The lens uses a second view of the same print at higher scale.
export default function Notice({ selected }: { selected: number }) {
  const pattern = useId();
  return (
    <svg className="notice" viewBox={`0 0 ${sheet.width} ${sheet.height}`} aria-hidden="true">
      <defs>
        <pattern id={pattern} width="12" height="12" patternUnits="userSpaceOnUse">
          <path d="M0 12 12 0" stroke="#9893cf" strokeWidth=".7" />
        </pattern>
      </defs>
      <g fill="#22203e">
        <g transform="translate(34 31)">
          <path d="M0 19 12 0h9L9 19zm11 0 8-12 8 12z" fill="#6339b7" />
          <text x="34" y="15" fontSize="12" fontWeight="800" letterSpacing=".55">
            EXAMPLE OPTICS
          </text>
          <text x="372" y="14" textAnchor="end" fontSize="10" fontFamily="var(--mono)" letterSpacing=".65">
            SYNTHETIC / 01
          </text>
        </g>
        <path d="M34 68H406" stroke="#c2bed3" />
        <text x="34" y="111" fontSize="34" fontWeight="800" letterSpacing="-1" wordSpacing="2">
          Price band notice
        </text>
        <text x="35" y="138" fontSize="14" fontWeight="650" fill="#5a576d">
          Example Optics Limited · Mainboard IPO
        </text>
        <rect x="34" y="164" width="372" height="35" rx="2" fill="#edeaf7" />
        <g fontSize="10.5" fontFamily="var(--mono)" letterSpacing=".9" fill="#55516b">
          <text x="46" y="186">
            OFFER DETAILS
          </text>
          <text x="267" y="186">
            VALUE
          </text>
        </g>
        {readings.map((r, i) => (
          <g
            key={r.label}
            className={selected === i ? undefined : "print-neighbor"}
            transform={`translate(0 ${firstLine + i * step})`}
          >
            {selected === i && (
              <g>
                <rect x="34" y="-26" width="372" height="52" fill="#fff6e8" />
                <rect x="34" y="-16" width="3" height="32" rx="1.5" fill="#ff671e" />
              </g>
            )}
            <text x="46" y="6" fontSize="16" fontWeight={selected === i ? 800 : 600}>
              {r.label}
            </text>
            {selected === i && (
              <g transform={`translate(${valueX} 0)`} fill="#ffdb86">
                <path className="print-marker" d="M-59-12 57-14 60 11-58 14-61 9Z" />
              </g>
            )}
            <text x={valueX} y="6" textAnchor="middle" fontSize="18" fontWeight="800" letterSpacing="-.35">
              {r.value}
            </text>
            <path d="M34 27H406" stroke="#d8d7e3" />
          </g>
        ))}
        <text
          x="405"
          textAnchor="end"
          y="400"
          fontSize="10.5"
          letterSpacing="1"
          fontFamily="var(--mono)"
          fill="#635d79"
        >
          ISSUE TIMELINE
        </text>
        <path d="M42 432H390" stroke="#aca0cf" strokeWidth="2" />
        {["Anchor bid", "Offer opens", "Offer closes"].map((label, i) => (
          <g key={label} transform={`translate(${42 + 142 * i} 432)`}>
            <circle r="6" fill="#7349be" stroke="white" strokeWidth="2" />
            <text x="-5" y="27" fontSize="12" fontWeight="800">
              {label}
            </text>
            <text x="-5" y="46" fontSize="12">
              {[12, 13, 15][i]} Oct 2026
            </text>
          </g>
        ))}
        <rect x="34" y="508" width="240" height="15" fill={`url(#${pattern})`} />
        <text x="406" y="521" fontSize="11" textAnchor="end" fontFamily="var(--mono)">
          01 / 01
        </text>
      </g>
    </svg>
  );
}
