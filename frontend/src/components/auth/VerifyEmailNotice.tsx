import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, KeyRound, Mail } from 'lucide-react'
import { authApi } from '../../api/auth'
import { useAuth } from '../../context/useAuth'
import { Button } from '../ui/Button'
import { Spinner } from '../ui/Spinner'

interface VerifyEmailNoticeProps {
  onOpenOtp?: () => void
}

export function VerifyEmailNotice({ onOpenOtp }: VerifyEmailNoticeProps = {}) {
  const { user, refetchUser } = useAuth()
  const [isResending, setIsResending] = useState(false)
  const [resendStatus, setResendStatus] = useState<string | null>(null)
  const [verificationError, setVerificationError] = useState<string | null>(
    null,
  )
  const [isVerifyingToken, setIsVerifyingToken] = useState(false)
  const [verificationSuccess, setVerificationSuccess] = useState(false)

  // Auto-verify if on verification path or explicit verify_token (never on reset-password)
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const isReset =
      window.location.pathname.includes('reset') || params.has('reset_token')
    if (isReset) return

    const isVerifyPath =
      window.location.pathname.includes('verify') || params.has('verify_token')
    const token = isVerifyPath
      ? params.get('token') || params.get('verify_token')
      : null

    if (!token) return

    let isMounted = true
    const verify = async () => {
      setIsVerifyingToken(true)
      setVerificationError(null)
      try {
        await authApi.verifyEmail(token)
        if (isMounted) {
          setVerificationSuccess(true)
          await refetchUser()
          // Clean token from URL
          const url = new URL(window.location.href)
          url.searchParams.delete('token')
          url.searchParams.delete('verify_token')
          window.history.replaceState({}, '', url.pathname + url.search)
        }
      } catch (err) {
        if (isMounted) {
          const msg = err instanceof Error ? err.message : 'Verification failed'
          // If already verified, treat gracefully as verified!
          if (msg.toLowerCase().includes('already verified')) {
            setVerificationSuccess(true)
            await refetchUser()
            const url = new URL(window.location.href)
            url.searchParams.delete('token')
            url.searchParams.delete('verify_token')
            window.history.replaceState({}, '', url.pathname + url.search)
          } else {
            setVerificationError(msg)
          }
        }
      } finally {
        if (isMounted) {
          setIsVerifyingToken(false)
        }
      }
    }

    void verify()

    return () => {
      isMounted = false
    }
  }, [refetchUser])

  const handleResend = async () => {
    if (!user || isResending) return
    setIsResending(true)
    setResendStatus(null)
    try {
      const res = await authApi.resendVerification(user.email)
      setResendStatus(res.message)
    } catch (err) {
      setResendStatus(
        err instanceof Error
          ? err.message
          : 'Failed to send verification email',
      )
    } finally {
      setIsResending(false)
    }
  }

  const bar = 'border-b px-4 py-2.5 text-[13px]'

  if (isVerifyingToken) {
    return (
      <div
        role="status"
        className={`${bar} flex items-center justify-center gap-2.5 border-line bg-sand text-ink-soft`}
      >
        <Spinner className="text-brand-600" />
        <span>Verifying your email address…</span>
      </div>
    )
  }

  if (verificationSuccess) {
    return (
      <div
        role="status"
        className={`${bar} flex items-center justify-center gap-2 border-emerald-200 bg-emerald-50 text-emerald-900`}
      >
        <CheckCircle2
          className="h-4 w-4 shrink-0 text-emerald-600"
          aria-hidden
        />
        <span className="font-medium">
          Email verified. You can now ask questions about your data.
        </span>
      </div>
    )
  }

  if (verificationError) {
    return (
      <div
        role="alert"
        className={`${bar} border-rose-200 bg-rose-50 text-rose-900`}
      >
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <span className="inline-flex items-start gap-2">
            <AlertTriangle
              className="mt-0.5 h-4 w-4 shrink-0 text-rose-600"
              aria-hidden
            />
            {verificationError}
          </span>
          {user && !user.is_verified && (
            <Button
              variant="link"
              onClick={handleResend}
              loading={isResending}
              loadingText="Sending…"
              className="text-rose-800 hover:text-rose-950"
            >
              Send a new link
            </Button>
          )}
        </div>
      </div>
    )
  }

  if (!user || user.is_verified) {
    return null
  }

  return (
    <div className={`${bar} border-amber-200 bg-amber-50 text-amber-950`}>
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="flex min-w-0 items-start gap-2">
          <AlertTriangle
            className="mt-0.5 h-4 w-4 shrink-0 text-amber-600"
            aria-hidden
          />
          <span className="min-w-0">
            <strong className="font-semibold">Verify your email</strong> (
            <span className="break-all">{user.email}</span>) to start asking
            questions.
          </span>
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {onOpenOtp && (
            <Button
              size="sm"
              onClick={onOpenOtp}
              icon={<KeyRound className="h-3.5 w-3.5" aria-hidden />}
              className="h-8"
            >
              Enter code
            </Button>
          )}
          {resendStatus ? (
            <span
              role="status"
              className="text-xs font-medium text-emerald-800"
            >
              {resendStatus}
            </span>
          ) : (
            <Button
              variant="secondary"
              size="sm"
              onClick={handleResend}
              loading={isResending}
              loadingText="Sending…"
              icon={<Mail className="h-3.5 w-3.5" aria-hidden />}
              className="h-8 border-amber-300 bg-white text-amber-900 hover:border-amber-400 hover:bg-amber-100"
            >
              Resend email
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
