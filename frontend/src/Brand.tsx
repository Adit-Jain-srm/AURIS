/**
 * The AURIS name, always in the brand colours: "AU" in orange, "RIS" in black. Use this
 * wherever the name is shown, in whatever case the sentence needs ("AURIS", "Auris").
 */
export default function Brand({ text = "AURIS", className = "" }: { text?: string; className?: string }) {
  return (
    <span className={`brand-word ${className}`.trim()}>
      <span className="brand-au">{text.slice(0, 2)}</span>
      <span className="brand-ris">{text.slice(2)}</span>
    </span>
  );
}
