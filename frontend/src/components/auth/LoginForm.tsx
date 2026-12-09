import { useState, type FormEvent } from 'react'
import { LogIn, Mail } from 'lucide-react'
import { useAuth } from '../../context/useAuth'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { PasswordField, TextField } from '../ui/Field'
import { ModalHeader } from '../ui/Modal'

export const LOGIN_TITLE_ID = 'login-title'

interface LoginFormProps {
  onSwitchToRegister: () => void
  onSwitchToForgotPassword: () => void
  onSuccess?: () => void
  initialError?: string | null
}

function GoogleIcon() {
  return (
    <svg className="h-4 w-4" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
      />
      <path
        fill="#34A853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
      />
      <path
        fill="#FBBC05"
        d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
      />
      <path
        fill="#EA4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
      />
    </svg>
  )
}

export function LoginForm({
  onSwitchToRegister,
  onSwitchToForgotPassword,
  onSuccess,
  initialError,
}: LoginFormProps) {
  const { login, isAuthBusy } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(initialError ?? null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isGoogleLoading, setIsGoogleLoading] = useState(false)

  const busy = isSubmitting || isGoogleLoading || isAuthBusy

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setError(null)
    setIsSubmitting(true)
    try {
      await login({ email: email.trim(), password })
      onSuccess?.()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid credentials')
      // The fieldset was disabled while signing in, which drops focus; put it back.
      requestAnimationFrame(() =>
        document.getElementById('login-password')?.focus(),
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleGoogleLogin = () => {
    if (busy) return
    setIsGoogleLoading(true)
    setError(null)
    // Full-page redirect to the backend, which redirects on to Google.
    window.location.href = '/api/v1/auth/google/login'
  }

  return (
    <div>
      <ModalHeader
        id={LOGIN_TITLE_ID}
        title="Sign in to Orvian"
        description="Ask questions about your synthetic invoices, customers and policies."
      />

      {error && (
        <Alert tone="error" className="mb-5">
          {error}
        </Alert>
      )}

      <form onSubmit={handleSubmit}>
        <fieldset
          disabled={busy}
          className="m-0 min-w-0 space-y-4 border-0 p-0"
        >
          <TextField
            id="login-email"
            label="Email address"
            icon={<Mail />}
            type="email"
            required
            autoComplete="email"
            inputMode="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="name@company.com"
          />
          <PasswordField
            id="login-password"
            label="Password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Enter your password"
            labelAction={
              <Button
                variant="link"
                className="text-[13px]"
                onClick={onSwitchToForgotPassword}
              >
                Forgot password?
              </Button>
            }
          />
          <Button
            type="submit"
            fullWidth
            loading={isSubmitting}
            loadingText="Signing in…"
            icon={<LogIn className="h-4 w-4" aria-hidden />}
            className="mt-2"
          >
            Sign in
          </Button>
        </fieldset>
      </form>

      <div className="my-6 flex items-center gap-3 text-xs text-ink-faint">
        <span className="h-px flex-1 bg-line" />
        or
        <span className="h-px flex-1 bg-line" />
      </div>

      <Button
        variant="secondary"
        fullWidth
        onClick={handleGoogleLogin}
        disabled={busy}
        loading={isGoogleLoading}
        loadingText="Redirecting to Google…"
        icon={<GoogleIcon />}
      >
        Continue with Google
      </Button>

      <p className="mt-6 text-center text-sm text-ink-muted">
        New to Orvian?{' '}
        <Button variant="link" onClick={onSwitchToRegister} disabled={busy}>
          Create account
        </Button>
      </p>
    </div>
  )
}
