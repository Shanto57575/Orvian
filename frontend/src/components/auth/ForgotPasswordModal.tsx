import { useState, type SubmitEvent } from 'react'
import { Mail, MailCheck, Send } from 'lucide-react'
import { authApi } from '../../api/auth'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'
import { TextField } from '../ui/Field'
import { Modal, ModalHeader } from '../ui/Modal'

interface ForgotPasswordModalProps {
  isOpen: boolean
  onClose: () => void
}

const TITLE_ID = 'forgot-title'

export function ForgotPasswordModal({
  isOpen,
  onClose,
}: ForgotPasswordModalProps) {
  const [email, setEmail] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  const handleSubmit = async (e: SubmitEvent) => {
    e.preventDefault()
    if (isSubmitting) return
    setError(null)
    setIsSubmitting(true)
    try {
      const res = await authApi.forgotPassword(email.trim())
      setSuccessMessage(res.message)
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Unable to request password reset',
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  // The email is sent as soon as the request reaches the server, so closing cannot cancel
  // it: close and Cancel stay disabled until the request settles.
  const handleClose = () => {
    if (isSubmitting) return
    setEmail('')
    setError(null)
    setSuccessMessage(null)
    onClose()
  }

  return (
    <Modal
      open={isOpen}
      onClose={handleClose}
      labelledBy={TITLE_ID}
      canClose={!isSubmitting}
    >
      <ModalHeader
        id={TITLE_ID}
        icon={successMessage ? <MailCheck /> : <Mail />}
        title={successMessage ? 'Check your inbox' : 'Reset your password'}
        description={
          successMessage
            ? undefined
            : "Enter your account email and we'll send a link that works for 15 minutes."
        }
      />

      {successMessage ? (
        <div className="space-y-5">
          <Alert tone="success">{successMessage}</Alert>
          <Button variant="dark" fullWidth onClick={handleClose}>
            Done
          </Button>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-5">
          {error && <Alert tone="error">{error}</Alert>}
          <TextField
            id="reset-email"
            label="Account email"
            icon={<Mail />}
            type="email"
            required
            autoComplete="email"
            inputMode="email"
            disabled={isSubmitting}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="name@company.com"
          />
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              variant="ghost"
              onClick={handleClose}
              disabled={isSubmitting}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              loading={isSubmitting}
              loadingText="Sending link…"
              icon={<Send className="h-4 w-4" aria-hidden />}
            >
              Send reset link
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}
