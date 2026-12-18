import { useState, type ComponentPropsWithoutRef } from "react";
import { Check, TriangleAlert, type LucideIcon } from "lucide-react";

type Props = ComponentPropsWithoutRef<"button"> & {
  icon: LucideIcon;
  label: string;
  success: string;
  pending: string;
  state: "ready" | "pending" | "success" | "error";
  failure?: string;
};

/** Keep the hit target and both icons mounted as feedback changes. */
export default function FeedbackButton({
  icon: Icon,
  state,
  label,
  pending,
  success,
  failure,
  className,
  onClick,
  ...button
}: Props) {
  const [uses, setUses] = useState(0);
  const labels = { ready: label, pending, success, error: failure ?? label };
  return (
    <button
      {...button}
      className={`btn feedback ${className ?? ""}${uses > 1 ? " repeat" : ""}`}
      data-state={state}
      aria-live="polite"
      aria-busy={state === "pending"}
      onClick={(e) => {
        setUses((count) => Math.min(2, count + 1));
        onClick?.(e);
      }}
    >
      <span className="feedback-icon" aria-hidden="true">
        <Icon size={16} />
        <Check size={16} />
        {failure && <TriangleAlert size={16} />}
      </span>
      <span className="feedback-label">
        <span aria-hidden="true">{label}</span>
        <span>{labels[state]}</span>
      </span>
    </button>
  );
}
