import { useEffect, useState } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { LogIn, ShieldCheck, X } from 'lucide-react'
import { queryClient } from './lib/queryClient'
import { AuthProvider } from './context/AuthContext'
import { useAuth } from './context/useAuth'
import { LoginForm } from './components/auth/LoginForm'
import { RegisterForm } from './components/auth/RegisterForm'
import { VerifyOtpModal } from './components/auth/VerifyOtpModal'
import { ForgotPasswordModal } from './components/auth/ForgotPasswordModal'
import { ResetPasswordModal } from './components/auth/ResetPasswordModal'
import { VerifyEmailNotice } from './components/auth/VerifyEmailNotice'
import { UserMenu } from './components/auth/UserMenu'
import { TryDemoButton } from './components/auth/TryDemoButton'
import { ServerStatusBanner } from './components/ServerStatusBanner'
import { ChatCard } from './components/chat/ChatCard'

const REPO_URL = 'https://github.com/Shanto57575/Orvian'

const PIPELINE_STEPS: { title: string; body: string }[] = [
  {
    title: 'Agent',
    body: 'The model (Gemini, then Groq, then OpenAI on rate limits or outages) picks which allowlisted tools to call.',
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
    <aside className="rounded-2xl border border-slate-200 bg-white p-5">
      <h2 className="text-sm font-semibold text-slate-900">How it answers</h2>
      <ol className="mt-3 space-y-3">
        {PIPELINE_STEPS.map((step, index) => (
          <li key={step.title} className="flex gap-3">
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-900 text-[10px] font-semibold text-white">
              {index + 1}
            </span>
            <div>
              <p className="text-xs font-semibold text-slate-800">
                {step.title}
              </p>
              <p className="mt-0.5 text-xs leading-relaxed text-slate-500">
                {step.body}
              </p>
            </div>
          </li>
        ))}
      </ol>
      <p className="mt-4 border-t border-slate-100 pt-3 text-[11px] leading-relaxed text-slate-500">
        Each answer shows the provider that served it, latency, and what it
        would cost at paid-plan prices.
      </p>
    </aside>
  )
}

function MainContent() {
  const { user, isAuthenticated } = useAuth()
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

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 font-sans text-slate-900">
      {/* Email Verification Banner */}
      <VerifyEmailNotice
        onOpenOtp={() => {
          if (user?.email) {
            setOtpEmail(user.email)
            setAuthView('otp')
          }
        }}
      />

      <ServerStatusBanner />

      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-xs">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900 text-sm font-bold text-white">
              O
            </div>
            <span className="text-base font-bold tracking-tight text-slate-900">
              Orvian
            </span>
            <span className="hidden items-center gap-1 text-xs text-slate-500 sm:inline-flex">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
              Synthetic Business Data Only
            </span>
          </div>

          <div className="flex items-center gap-2">
            {isAuthenticated ? (
              <UserMenu />
            ) : (
              <>
                <TryDemoButton />
                <button
                  type="button"
                  onClick={() => setAuthView('login')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
                >
                  <LogIn className="h-3.5 w-3.5" />
                  <span>Sign In</span>
                </button>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-5 py-8">
        <div className="max-w-3xl">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Synthetic Business Data Assistant
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-slate-600">
            Ask about invoices, customers and company policy. Orvian answers
            from read-only database tools and policy documents, cites its
            sources, and says when it does not know.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_280px]">
          <section aria-label="AI Operations Analyst">
            <ChatCard
              onOpenAuth={() => setAuthView('login')}
              onOpenOtp={() => {
                if (user?.email) {
                  setOtpEmail(user.email)
                  setAuthView('otp')
                }
              }}
            />
          </section>
          <HowItWorks />
        </div>
      </main>

      {/* Auth Modal Overlay */}
      {authView && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="relative">
            <button
              type="button"
              onClick={() => setAuthView(null)}
              className="absolute -top-3 -right-3 z-10 flex h-8 w-8 items-center justify-center rounded-full bg-white text-slate-500 shadow-md transition hover:bg-slate-100 hover:text-slate-800"
              aria-label="Close dialog"
            >
              <X className="h-4 w-4" />
            </button>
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
            ) : (
              <VerifyOtpModal
                email={otpEmail}
                onSuccess={() => setAuthView(null)}
                onSwitchToLogin={() => setAuthView('login')}
              />
            )}
          </div>
        </div>
      )}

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

      <footer className="border-t border-slate-200 bg-white py-5 text-center text-xs text-slate-500">
        Orvian &middot; all data is synthetic &middot;{' '}
        <a
          href={REPO_URL}
          className="font-medium text-slate-700 underline-offset-2 hover:underline"
          target="_blank"
          rel="noreferrer"
        >
          Source on GitHub
        </a>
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
