// Measured figures only. Sources: Docs/time-measurement.md (18 Dec 2026, local run on the
// hackathon packet) and Docs/mvp-readiness.md. Update both together.
const figures = [
  { value: "604", label: "pages read" },
  { value: "2.7 min", label: "to first drafts" },
  { value: "54/54", label: "mandatory fields" },
  { value: "2-person", label: "sign-off" },
];

/** A single line of proof under the hero's actions. */
export default function Impact() {
  return (
    <div className="hero-proof">
      <dl
        aria-label="Measured on the hackathon packet"
        title="Measured locally on the hackathon IPO packet, 18 Dec 2026. Review time is extra."
      >
        {figures.map((f) => (
          <div key={f.label}>
            <dt>{f.value}</dt>
            <dd>{f.label}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
