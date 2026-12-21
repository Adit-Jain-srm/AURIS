import "./pageloader.css";

// Widths of the printed lines on the sheet; a marked line is a figure that gets picked out.
const LINES = [
  { width: 62 },
  { width: 90 },
  { width: 78, mark: true },
  { width: 94 },
  { width: 56 },
  { width: 86, mark: true },
  { width: 72 },
  { width: 92 },
  { width: 48, mark: true },
];

/** A page being read: the one picture used for every wait. Decorative; the caller says what loads. */
export default function LoaderSheet() {
  return (
    <span className="loader-stage" aria-hidden="true">
      <span className="loader-sheet loader-behind" />
      <span className="loader-sheet">
        {LINES.map((line, i) => (
          <span
            key={i}
            className={line.mark ? "loader-line loader-mark" : "loader-line"}
            style={{ width: `${line.width}%`, animationDelay: `${0.18 * i + 0.1}s` }}
          />
        ))}
        <span className="loader-laser" />
      </span>
    </span>
  );
}
