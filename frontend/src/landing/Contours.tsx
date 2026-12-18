import { memo } from "react";

// Two families of engraved lines, like the guilloche on a share certificate.
// Only the completed sheets move. Paths are never recalculated during an animation.
export const Contours = memo(function Contours({ reverse = false }: { reverse?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      className={reverse ? "contours counterprint" : "contours"}
      viewBox="0 0 1500 900"
      preserveAspectRatio="none"
      fill="none"
      stroke="currentColor"
      strokeWidth=".86"
    >
      {Array.from({ length: reverse ? 24 : 40 }, (_, i) => (
        <path
          key={i}
          vectorEffect="non-scaling-stroke"
          d={
            reverse
              ? `M-140 ${875 + i * 4} C320 ${1080 - i * 9}, 508 ${645 + i * 8}, 865 ${762 + i * 4} S1150 ${280 + i * 6},1650 ${280 - i * 12}`
              : `M-140 ${719 + i * 6} C290 ${545 + i * 7}, 458 ${1095 - i * 4}, 825 ${724 + i * 3} S1230 ${165 + i * 10},1650 ${6 + i * 10}`
          }
        />
      ))}
    </svg>
  );
});
