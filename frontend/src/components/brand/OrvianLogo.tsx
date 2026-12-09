/**
 * Orvian mark: an "O" drawn as an orbit with one orange point resting in its gap, the single
 * piece of evidence an answer is pinned to. Same geometry as public/favicon.svg.
 */
export function OrvianMark({ className = 'h-8 w-8' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <rect width="32" height="32" rx="8" fill="#1e2b3a" />
      <path
        d="M23.878 14.611A8 8 0 1 1 17.389 8.122"
        fill="none"
        stroke="#fbf6ee"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <circle cx="21.657" cy="10.343" r="2.1" fill="#ff6b3d" />
    </svg>
  )
}

/** Mark plus wordmark, as shown in the navbar. */
export function OrvianLogo() {
  return (
    <span className="inline-flex items-center gap-2.5">
      <OrvianMark />
      <span className="text-[17px] font-extrabold tracking-tight text-ink">
        Orvian
      </span>
    </span>
  )
}
