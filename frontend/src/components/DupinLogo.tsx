import { useId } from 'react'

interface Props {
  size?: number
  showWordmark?: boolean
  className?: string
}

/** Bespoke Dupin "Prism D" emblem (bold architectural D + lens slash + 4-point intelligence spark). */
export function DupinLogo({ size = 28, showWordmark = false, className = '' }: Props) {
  const uid = useId().replace(/:/g, '')
  const bgId = `dupin-bg-${uid}`
  const glowId = `dupin-glow-${uid}`

  const mark = (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className="shrink-0"
      style={{ filter: 'drop-shadow(0 2px 6px rgba(49, 46, 129, 0.28))' }}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={bgId} x1="4" y1="2" x2="60" y2="62" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#312E81" />
          <stop offset="48%" stopColor="#4F46E5" />
          <stop offset="100%" stopColor="#0EA5E9" />
        </linearGradient>
        <radialGradient id={glowId} cx="0.22" cy="0.18" r="0.68">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.28" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0" />
        </radialGradient>
      </defs>

      <rect x="0" y="0" width="64" height="64" rx="16" fill={`url(#${bgId})`} />
      <rect x="0" y="0" width="64" height="64" rx="16" fill={`url(#${glowId})`} />
      <rect
        x="0.75"
        y="0.75"
        width="62.5"
        height="62.5"
        rx="15.25"
        stroke="rgba(255,255,255,0.22)"
        strokeWidth="1"
      />

      <path d="M42.5 42.5L51.5 51.5" stroke="#7DD3FC" strokeWidth="5.2" strokeLinecap="round" />
      <path
        d="M17.5 15.5V48.5H31.5C41.8 48.5 48.5 41.6 48.5 32C48.5 22.4 41.8 15.5 31.5 15.5H17.5Z"
        stroke="#FFFFFF"
        strokeWidth="6.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />

      <path
        d="M32.5 24.5L34.4 30.1L40 32L34.4 33.9L32.5 39.5L30.6 33.9L25 32L30.6 30.1Z"
        fill="#E0F2FE"
      />
    </svg>
  )

  if (!showWordmark) {
    return mark
  }

  return (
    <span className={`inline-flex items-center gap-2 ${className}`}>
      {mark}
      <span
        className="text-[14.5px] font-semibold tracking-[-0.02em]"
        style={{ color: 'var(--color-ink)' }}
      >
        Dupin
      </span>
    </span>
  )
}
