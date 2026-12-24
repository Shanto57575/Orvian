import { useEffect, useState } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { LogIn, ShieldCheck } from 'lucide-react'
import { queryClient } from './lib/queryClient'
import { AuthProvider } from './context/AuthContext'
import { useAuth } from './context/useAuth'
import { useCompany } from './context/useCompany'
import { LOGIN_TITLE_ID, LoginForm } from './components/auth/LoginForm'
import { REGISTER_TITLE_ID, RegisterForm } from './components/auth/RegisterForm'
import { OTP_TITLE_ID, VerifyOtpModal } from './components/auth/VerifyOtpModal'
import { ForgotPasswordModal } from './components/auth/ForgotPasswordModal'
import { ResetPasswordModal } from './components/auth/ResetPasswordModal'
import { VerifyEmailNotice } from './components/auth/VerifyEmailNotice'
import { UserMenu } from './components/auth/UserMenu'
import { TryDemoButton } from './components/auth/TryDemoButton'
import { ServerStatusBanner } from './components/ServerStatusBanner'
import { ChatCard } from './components/chat/ChatCard'
import { OrvianLogo } from './components/brand/OrvianLogo'
import { Button } from './components/ui/Button'
import { Modal } from './components/ui/Modal'
import { Spinner } from './components/ui/Spinner'

const REPO_URL = 'https://github.com/Shanto57575/Orvian'

const PIPELINE_STEPS: { title: string; body: string }[] = [
  {
    title: 'Agent',
    body: 'The AI model picks which allowlisted tools to call. If its provider is down or rate limited, the next one takes over.',
  },
  {
    title: 'Tools',
    body: 'Arguments are validated by strict Pydantic models. Queries are fixed, parameterized and read-only, scoped to your account.',
  },
  {
    title: 'Verify',
    body: 'Citations not actually retrieved are removed; figures with no supporting tool result block the answer.',
  },
  {
    title: 'Respond or abstain',
    body: 'A grounded answer with citations, or an explicit "I can\u2019t verify that".',
  },
]

function HowItWorks() {
  return (
    <aside className="rounded-2xl bg-ink p-5 text-sand sm:p-6 lg:sticky lg:top-24">
      <h2 className="text-[15px] font-bold text-white">How it answers</h2>
      <ol className="mt-4 space-y-4">
        {PIPELINE_STEPS.map((step, index) => (
          <li key={step.title} className="flex gap-3">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-500 text-xs font-bold text-ink">
              {index + 1}
            </span>
            <div className="min-w-0">
              <p className="text-[13px] font-semibold text-white">
                {step.title}
              </p>
              <p className="mt-0.5 text-[13px] leading-relaxed text-sand/75">
                {step.body}
              </p>
            </div>
          </li>
        ))}
      </ol>
      <p className="mt-5 border-t border-white/10 pt-4 text-xs leading-relaxed text-sand/70">
        Each answer shows the provider that served it, latency, and what it
        would cost at paid-plan prices.
      </p>
    </aside>
  )
}

function MainContent() {
  const { user, isAuthenticated, isDemo, isLoading, isAuthBusy } = useAuth()
  const { company } = useCompany()
  const dataLabel = company?.can_manage
    ? 'Your private company data'
    : !isAuthenticated || isDemo || company
      ? 'Synthetic data only'
      : null
  const [authView, setAuthView] = useState<'login' | 'register' | 'otp' | null>(
    null,
  )
  const [otpEmail, setOtpEmail] = useState('')
  const [isForgotOpen, setIsForgotOpen] = useState(false)
  const [resetToken, setResetToken] = useState<string | null>(null)
  const [authError, setAuthError] = useState<string | null>(null)

  // Check URL query parameters for reset token or OAuth errors
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const token = params.get('token')
    const isResetPath =
      window.location.pathname.includes('reset') || params.has('reset_token')
    if (token && isResetPath) {
      setResetToken(token)
    }

    const errorParam = params.get('auth_error') || params.get('error')
    if (errorParam) {
      setAuthError(errorParam)
      setAuthView('login')
      const cleanUrl = new URL(window.location.href)
      cleanUrl.searchParams.delete('auth_error')
      cleanUrl.searchParams.delete('error')
      window.history.replaceState({}, '', cleanUrl.pathname + cleanUrl.search)
    }
  }, [])

  const openOtp = () => {
    if (user?.email) {
      setOtpEmail(user.email)
      setAuthView('otp')
    }
  }

  const authTitleId =
    authView === 'register'
      ? REGISTER_TITLE_ID
      : authView === 'otp'
        ? OTP_TITLE_ID
        : LOGIN_TITLE_ID

  return (
    <div className="flex min-h-dvh flex-col bg-canvas text-ink">
      <a
        href="#main"
        className="cursor-pointer sr-only z-50 rounded-lg bg-ink px-3 py-2 text-sm font-semibold text-white focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>

      <VerifyEmailNotice onOpenOtp={openOtp} />
      <ServerStatusBanner />

      <header className="sticky top-0 z-30 border-b border-line bg-canvas/90 backdrop-blur-md supports-[backdrop-filter]:bg-canvas/75">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-4">
            <OrvianLogo />
            {dataLabel && (
              <span className="hidden items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink-muted md:inline-flex">
                <ShieldCheck
                  className="h-3.5 w-3.5 text-emerald-600"
                  aria-hidden
                />
                {dataLabel}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            {isLoading ? (
              <span role="status" className="flex h-9 items-center px-2">
                <Spinner className="text-ink-faint" />
                <span className="sr-only">Checking your session</span>
              </span>
            ) : isAuthenticated ? (
              <UserMenu />
            ) : (
              <>
                <TryDemoButton />
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setAuthView('login')}
                  disabled={isAuthBusy}
                  icon={<LogIn className="h-3.5 w-3.5" aria-hidden />}
                >
                  Sign in
                </Button>
              </>
            )}
          </div>
        </div>
      </header>

      <main
        id="main"
        className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-4 pt-8 pb-12 sm:gap-8 sm:px-6 sm:pt-12"
      >
        <div className="max-w-3xl">
          <h1 className="text-[28px] leading-[1.15] font-extrabold tracking-tight text-balance text-ink sm:text-4xl lg:text-[42px]">
            Business answers you can check
          </h1>
          <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-pretty text-ink-muted sm:text-base">
            Ask about invoices, customers and company policy. Orvian answers
            from read-only database tools and policy documents, cites its
            sources, and says when it does not know.
          </p>
        </div>

        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
          <section aria-label="Ask Orvian" className="min-w-0">
            <ChatCard
              key={user?.id ?? 'signed-out'}
              onOpenAuth={() => setAuthView('login')}
              onOpenOtp={openOtp}
            />
          </section>
          <HowItWorks />
        </div>
      </main>

      <Modal
        open={authView !== null}
        onClose={() => {
          setAuthError(null)
          setAuthView(null)
        }}
        labelledBy={authTitleId}
        canClose={!isAuthBusy}
        contentKey={authView ?? undefined}
      >
        {authView === 'login' ? (
          <LoginForm
            initialError={authError}
            onSwitchToRegister={() => {
              setAuthError(null)
              setAuthView('register')
            }}
            onSwitchToForgotPassword={() => {
              setAuthError(null)
              setAuthView(null)
              setIsForgotOpen(true)
            }}
            onSuccess={() => {
              setAuthError(null)
              setAuthView(null)
            }}
          />
        ) : authView === 'register' ? (
          <RegisterForm
            onSwitchToLogin={() => setAuthView('login')}
            onRegistered={(email) => {
              setOtpEmail(email)
              setAuthView('otp')
            }}
          />
        ) : authView === 'otp' ? (
          <VerifyOtpModal
            email={otpEmail}
            onSuccess={() => setAuthView(null)}
            onSwitchToLogin={() => setAuthView('login')}
          />
        ) : null}
      </Modal>

      {/* Forgot Password Modal */}
      <ForgotPasswordModal
        isOpen={isForgotOpen}
        onClose={() => setIsForgotOpen(false)}
      />

      {/* Reset Password Modal (URL Token Triggered) */}
      {resetToken && (
        <ResetPasswordModal
          token={resetToken}
          onClose={() => {
            setResetToken(null)
            const cleanUrl = new URL(window.location.href)
            cleanUrl.searchParams.delete('token')
            cleanUrl.searchParams.delete('reset_token')
            window.history.replaceState(
              {},
              '',
              cleanUrl.search ? cleanUrl.pathname + cleanUrl.search : '/',
            )
          }}
          onSuccess={() => {
            setResetToken(null)
            const cleanUrl = new URL(window.location.href)
            cleanUrl.searchParams.delete('token')
            cleanUrl.searchParams.delete('reset_token')
            window.history.replaceState(
              {},
              '',
              cleanUrl.search ? cleanUrl.pathname + cleanUrl.search : '/',
            )
            setAuthView('login')
          }}
        />
      )}

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-2 px-4 py-6 text-[13px] text-ink-muted sm:flex-row sm:px-6">
          <p>Orvian. The demo company and its records are synthetic.</p>
          <a
            href={REPO_URL}
            className="cursor-pointer font-semibold text-ink-soft underline-offset-4 hover:text-brand-700 hover:underline"
            target="_blank"
            rel="noreferrer"
          >
            Source on GitHub
          </a>
        </div>
      </footer>
    </div>
  )
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MainContent />
      </AuthProvider>
    </QueryClientProvider>
  )
}

export default App
