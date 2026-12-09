import { useState, type FormEvent } from 'react'
import { KeyRound, LogIn } from 'lucide-react'
import { authApi } from '../../api/auth'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { PasswordField } from '../ui/Field'
import { Modal, ModalHeader } from '../ui/Modal'

interface ResetPasswordModalProps {
  token: string
  onClose: () => void
  onSuccess: () => void
}

const TITLE_ID = 'reset-title'

export function ResetPasswordModal({
  token,
  onClose,
  onSuccess,
}: ResetPasswordModalProps) {
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isDone, setIsDone] = useState(false)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (isSubmitting) return
    setError(null)

    if (newPassword.length < 8) {
      setError('Password must be at least 8 characters long.')
      return
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }

    setIsSubmitting(true)
    try {
      await authApi.resetPassword({ token, new_password: newPassword })
      setIsDone(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to reset password.')
    } finally {
      setIsSubmitting(false)
    }
  }

  // Once sent, the reset cannot be undone by closing, so closing waits for the result.
  const handleClose = () => {
    if (!isSubmitting) onClose()
  }

  return (
    <Modal
      open
      onClose={isDone ? onSuccess : handleClose}
      labelledBy={TITLE_ID}
      canClose={!isSubmitting}
    >
      <ModalHeader
        id={TITLE_ID}
        icon={<KeyRound />}
        title={isDone ? 'Password updated' : 'Set a new password'}
        description={
          isDone
            ? undefined
            : 'Choose a password you have not used here before.'
        }
      />

      {isDone ? (
        <div className="space-y-5">
          <Alert tone="success">
            Your password was reset and every existing session was signed out.
            Sign in with your new password.
          </Alert>
          <Button
            fullWidth
            onClick={onSuccess}
            icon={<LogIn className="h-4 w-4" aria-hidden />}
          >
            Sign in now
          </Button>
        </div>
      ) : (
        <form onSubmit={handleSubmit}>
          <fieldset
            disabled={isSubmitting}
            className="m-0 min-w-0 space-y-4 border-0 p-0"
          >
            {error && <Alert tone="error">{error}</Alert>}
            <PasswordField
              id="new-password"
              label="New password"
              required
              minLength={8}
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Create a password"
              hint="At least 8 characters."
            />
            <PasswordField
              id="confirm-new-password"
              label="Confirm new password"
              required
              minLength={8}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Repeat your new password"
            />
            <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
              <Button variant="ghost" onClick={handleClose}>
                Cancel
              </Button>
              <Button
                type="submit"
                loading={isSubmitting}
                loadingText="Updating…"
              >
                Update password
              </Button>
            </div>
          </fieldset>
        </form>
      )}
    </Modal>
  )
}
