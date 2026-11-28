// GhostShift logo (Requirement 31.3): an original inline SVG of a shipping carton with a ghost motif.
// No external asset. Decorative (aria-hidden) beside the text wordmark; titled when it stands alone.
import { useId } from "react";

export function Logo({ size = 32, decorative = true }: { size?: number; decorative?: boolean }) {
  const titleId = useId();
  return (
    <svg
      className="logo"
      width={size}
      height={size}
      viewBox="0 0 48 48"
      role={decorative ? undefined : "img"}
      aria-hidden={decorative ? true : undefined}
      aria-labelledby={decorative ? undefined : titleId}
      focusable="false"
    >
      {!decorative && <title id={titleId}>GhostShift logo: a shipping carton with a ghost</title>}
      {/* Carton body and lid (amber). */}
      <path d="M6 16 24 8l18 8v18L24 42 6 34Z" fill="#2a2008" stroke="#f2a900" strokeWidth="2" strokeLinejoin="round" />
      <path d="M6 16 24 24l18-8M24 24v18" fill="none" stroke="#f2a900" strokeWidth="2" strokeLinejoin="round" />
      {/* Ghost rising from the carton (violet): rounded head, wavy hem, two eyes. */}
      <path
        d="M16 30v-9a8 8 0 0 1 16 0v9l-3-2.5-2.5 2.5-2.5-2.5-2.5 2.5-2.5-2.5Z"
        fill="#2a1f4d"
        stroke="#b79cff"
        strokeWidth="2"
        strokeLinejoin="round"
      />
      <circle cx="21" cy="21" r="1.6" fill="#e3d7ff" />
      <circle cx="27" cy="21" r="1.6" fill="#e3d7ff" />
    </svg>
  );
}
