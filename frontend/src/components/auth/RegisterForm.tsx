import { useState, type FormEvent } from 'react'
import { Mail, User as UserIcon, UserPlus } from 'lucide-react'
import { useAuth } from '../../context/useAuth'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { PasswordField, TextField } from '../ui/Field'
import { ModalHeader } from '../ui/Modal'

export const REGISTER_TITLE_ID = 'register-title'

interface RegisterFormProps {
  onSwitchToLogin: () => void
  onRegistered: (email: string) => void
}

export function RegisterForm({
  onSwitchToLogin,
  onRegistered,
}: RegisterFormProps) {
  const { register, isAuthBusy } = useAuth()
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const busy = isSubmitting || isAuthBusy

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setError(null)

    if (password.length < 8) {
      setError('Password must be at least 8 characters long.')
      return
    }
    if (password !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }

    const normalizedEmail = email.trim()
    setIsSubmitting(true)
    try {
      await register({
        email: normalizedEmail,
        password,
        full_name: fullName.trim() || undefined,
      })
      onRegistered(normalizedEmail)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Registration failed. Please try again.',
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div>
      <ModalHeader
        id={REGISTER_TITLE_ID}
        title="Create an account"
        description="We'll email you a 6-digit code to confirm your address."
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
            id="register-name"
            label="Full name (optional)"
            icon={<UserIcon />}
            type="text"
            autoComplete="name"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            placeholder="Alex Morgan"
          />
          <TextField
            id="register-email"
            label="Email address"
            icon={<Mail />}
            type="email"
            required
            autoComplete="email"
            inputMode="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
          />
          <PasswordField
            id="register-password"
            label="Password"
            required
            minLength={8}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Create a password"
            hint="At least 8 characters."
          />
          <PasswordField
            id="register-confirm"
            label="Confirm password"
            required
            minLength={8}
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            placeholder="Repeat your password"
          />
          <Button
            type="submit"
            fullWidth
            loading={isSubmitting}
            loadingText="Creating account…"
            icon={<UserPlus className="h-4 w-4" aria-hidden />}
            className="mt-2"
          >
            Create account
          </Button>
        </fieldset>
      </form>

      <p className="mt-6 text-center text-sm text-ink-muted">
        Already have an account?{' '}
        <Button variant="link" onClick={onSwitchToLogin} disabled={busy}>
          Sign in
        </Button>
      </p>
    </div>
  )
}
