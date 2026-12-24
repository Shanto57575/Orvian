import {
  useState,
  useRef,
  useEffect,
  useCallback,
  type SubmitEvent,
  type ClipboardEvent,
  type KeyboardEvent,
  type ChangeEvent,
} from 'react'
import { ArrowLeft, KeyRound, RotateCcw, ShieldCheck } from 'lucide-react'
import { useAuth } from '../../context/useAuth'
import { authApi } from '../../api/auth'
import { cn } from '../../lib/utils'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { ModalHeader } from '../ui/Modal'

export const OTP_TITLE_ID = 'otp-title'

interface VerifyOtpModalProps {
  email: string
  onSuccess: () => void
  onSwitchToLogin: () => void
}

export function VerifyOtpModal({
  email,
  onSuccess,
  onSwitchToLogin,
}: VerifyOtpModalProps) {
  const { verifyOtp } = useAuth()
  const [digits, setDigits] = useState<string[]>(['', '', '', '', '', ''])
  const [error, setError] = useState<string | null>(null)
  const [infoMessage, setInfoMessage] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isResending, setIsResending] = useState(false)
  const [resendCountdown, setResendCountdown] = useState(60)

  const inputRefs = useRef<(HTMLInputElement | null)[]>([])

  useEffect(() => {
    inputRefs.current[0]?.focus()
  }, [])

  useEffect(() => {
    if (resendCountdown > 0) {
      const timer = setTimeout(() => setResendCountdown((c) => c - 1), 1000)
      return () => clearTimeout(timer)
    }
  }, [resendCountdown])

  const submitOtp = useCallback(
    async (codeToVerify: string) => {
      if (isSubmitting) return
      setError(null)
      setInfoMessage(null)

      if (codeToVerify.length !== 6) {
        setError('Please enter all 6 digits of your verification code.')
        return
      }

      setIsSubmitting(true)
      try {
        await verifyOtp({ email, otp: codeToVerify })
        onSuccess()
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : 'Invalid or expired verification code. Please try again.',
        )
      } finally {
        setIsSubmitting(false)
      }
    },
    [email, isSubmitting, onSuccess, verifyOtp],
  )

  const handleBoxChange = (index: number, e: ChangeEvent<HTMLInputElement>) => {
    const rawVal = e.target.value.replace(/\D/g, '')
    if (!rawVal) {
      const updated = [...digits]
      updated[index] = ''
      setDigits(updated)
      return
    }

    const char = rawVal.slice(-1)
    const updated = [...digits]
    updated[index] = char
    setDigits(updated)
    setError(null)

    // Advance to next box
    if (index < 5) {
      inputRefs.current[index + 1]?.focus()
    }

    // If all 6 digits are entered, automatically verify without clicking
    const fullCode = updated.join('')
    if (fullCode.length === 6 && !updated.includes('')) {
      submitOtp(fullCode)
    }
  }

  const handleKeyDown = (index: number, e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Backspace') {
      if (!digits[index] && index > 0) {
        e.preventDefault()
        const updated = [...digits]
        updated[index - 1] = ''
        setDigits(updated)
        inputRefs.current[index - 1]?.focus()
      }
    } else if (e.key === 'ArrowLeft' && index > 0) {
      e.preventDefault()
      inputRefs.current[index - 1]?.focus()
    } else if (e.key === 'ArrowRight' && index < 5) {
      e.preventDefault()
      inputRefs.current[index + 1]?.focus()
    }
  }

  const handlePaste = (e: ClipboardEvent<HTMLInputElement>) => {
    e.preventDefault()
    const pasted = e.clipboardData
      .getData('text')
      .trim()
      .replace(/\D/g, '')
      .slice(0, 6)

    if (!pasted) return

    const updated = ['', '', '', '', '', '']
    for (let i = 0; i < pasted.length; i++) {
      const char = pasted[i]
      if (char) {
        updated[i] = char
      }
    }
    setDigits(updated)
    setError(null)

    const nextIndex = Math.min(pasted.length, 5)
    inputRefs.current[nextIndex]?.focus()

    // If 6 digits pasted, trigger automatic verification immediately
    if (pasted.length === 6) {
      submitOtp(pasted)
    }
  }

  const handleManualSubmit = (e: SubmitEvent) => {
    e.preventDefault()
    submitOtp(digits.join(''))
  }

  const handleResend = async () => {
    if (resendCountdown > 0 || isResending) return
    setIsResending(true)
    setError(null)
    try {
      await authApi.resendOtp(email)
      setInfoMessage('A new 6-digit verification code has been sent!')
      setResendCountdown(60)
      setDigits(['', '', '', '', '', ''])
      inputRefs.current[0]?.focus()
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Failed to resend code. Please try again.',
      )
    } finally {
      setIsResending(false)
    }
  }

  const isComplete = digits.every((d) => d.length === 1)
  const busy = isSubmitting || isResending

  return (
    <div>
      <ModalHeader
        id={OTP_TITLE_ID}
        icon={<KeyRound />}
        title="Check your email"
        description={
          <>
            Enter the 6-digit code we sent to
            <strong className="mt-0.5 block font-semibold [overflow-wrap:anywhere] text-ink">
              {email}
            </strong>
          </>
        }
      />

      {error && (
        <Alert tone="error" className="mb-5">
          {error}
        </Alert>
      )}
      {infoMessage && (
        <Alert tone="success" className="mb-5">
          {infoMessage}
        </Alert>
      )}

      <form onSubmit={handleManualSubmit} className="flex flex-col gap-6">
        <fieldset className="min-w-0">
          <legend className="sr-only">6-digit verification code</legend>
          <div className="flex items-center justify-between gap-1.5 sm:justify-center sm:gap-2.5">
            {digits.map((digit, index) => (
              <input
                key={index}
                ref={(el) => {
                  inputRefs.current[index] = el
                }}
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="\d*"
                maxLength={1}
                value={digit}
                disabled={isSubmitting}
                aria-label={`Digit ${index + 1} of 6`}
                onChange={(e) => handleBoxChange(index, e)}
                onKeyDown={(e) => handleKeyDown(index, e)}
                onPaste={handlePaste}
                onFocus={(e) => e.target.select()}
                className={cn(
                  'h-13 w-full max-w-12 min-w-0 rounded-xl border-2 text-center text-2xl font-bold tabular-nums text-ink transition-colors sm:h-14',
                  'focus:border-brand-500 focus:bg-surface focus:ring-4 focus:ring-brand-500/15 focus:outline-none disabled:opacity-50',
                  digit
                    ? 'border-brand-500 bg-brand-50'
                    : 'border-line-strong bg-canvas hover:border-brand-400',
                )}
              />
            ))}
          </div>
        </fieldset>

        <Button
          type="submit"
          fullWidth
          disabled={!isComplete || isResending}
          loading={isSubmitting}
          loadingText="Verifying…"
          icon={<ShieldCheck className="h-4 w-4" aria-hidden />}
        >
          Verify and sign in
        </Button>
      </form>

      <div className="mt-6 flex flex-col items-center gap-3 border-t border-line pt-5 text-sm text-ink-muted">
        <p className="flex flex-wrap items-center justify-center gap-x-1.5 gap-y-1">
          <span>Didn&apos;t get it?</span>
          <Button
            variant="link"
            onClick={handleResend}
            disabled={resendCountdown > 0 || isSubmitting}
            loading={isResending}
            loadingText="Sending…"
            icon={<RotateCcw className="h-3.5 w-3.5" aria-hidden />}
            className="disabled:no-underline"
          >
            {resendCountdown > 0
              ? `Resend code in ${resendCountdown}s`
              : 'Resend code'}
          </Button>
        </p>
        <Button
          variant="ghost"
          size="sm"
          onClick={onSwitchToLogin}
          disabled={busy}
          icon={<ArrowLeft className="h-4 w-4" aria-hidden />}
        >
          Back to sign in
        </Button>
      </div>
    </div>
  )
}
