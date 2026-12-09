/**
 * Orvian mark: an "O" drawn as an orbit with one blue point resting in its gap, the single
 * piece of evidence an answer is pinned to. Same geometry as public/favicon.svg.
 */
export function OrvianMark({ className = 'h-7 w-7' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <rect width="32" height="32" rx="8" fill="#0f172a" />
      <path
        d="M23.878 14.611A8 8 0 1 1 17.389 8.122"
        fill="none"
        stroke="#ffffff"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <circle cx="21.657" cy="10.343" r="2.1" fill="#3b82f6" />
    </svg>
  )
}

/** Mark plus wordmark, as shown in the navbar. */
export function OrvianLogo() {
  return (
    <span className="inline-flex items-center gap-2.5">
      <OrvianMark />
      <span className="text-base font-bold tracking-tight text-slate-900">
        Orvian
      </span>
    </span>
  )
}
