import { useEffect, useRef, useState } from 'react'
import {
  ArrowUp,
  KeyRound,
  LogIn,
  MessageSquareText,
  RotateCcw,
  ShieldCheck,
  Square,
} from 'lucide-react'
import { chatApi, ChatApiError } from '../../api/chat'
import { useAuth } from '../../context/useAuth'
import { cn } from '../../lib/utils'
import type { ChatHistoryTurn, ChatMessageItem } from '../../types/chat'
import { TryDemoButton } from '../auth/TryDemoButton'
import { Button } from '../ui/Button'
import { Spinner } from '../ui/Spinner'
import {
  AssistantMessage,
  LiveAnswer,
  type LiveAnswerState,
} from './AssistantMessage'

const SUGGESTED_QUESTIONS = [
  'What was invoiced revenue and collected cash in September 2026?',
  'Which invoices are currently overdue and by how many days?',
  'Which overdue invoices breach company collections policy and what tier applies?',
  'What is our policy on accepting cryptocurrency for pet insurance claims?',
]

const MAX_CHARS = 2000

interface ChatCardProps {
  onOpenAuth: () => void
  onOpenOtp: () => void
}

function newId(offset = 0): string {
  return typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : String(Date.now() + offset)
}

// Earlier exchanges sent with a question so follow-ups ("summarize that") have context.
// The server keeps only the most recent few and trims long answers further.
const HISTORY_MESSAGES = 6
const HISTORY_CHARS = 4000

function recentHistory(messages: ChatMessageItem[]): ChatHistoryTurn[] {
  const turns: ChatHistoryTurn[] = []
  messages.forEach((msg, index) => {
    const answer = messages[index + 1]
    const answered =
      msg.role === 'user' &&
      answer?.role === 'assistant' &&
      answer.status !== 'error' &&
      answer.status !== 'stopped'
    if (!answered) return
    turns.push(
      { role: 'user', content: msg.content.slice(0, HISTORY_CHARS) },
      { role: 'assistant', content: answer.content.slice(0, HISTORY_CHARS) },
    )
  })
  return turns.slice(-HISTORY_MESSAGES)
}

function nowLabel(): string {
  return new Date().toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function ChatCard({ onOpenAuth, onOpenOtp }: ChatCardProps) {
  const {
    isAuthenticated,
    isVerified,
    isDemo,
    isLoading: isAuthLoading,
    isAuthBusy,
  } = useAuth()
  const [messages, setMessages] = useState<ChatMessageItem[]>([])
  const [inputValue, setInputValue] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [live, setLive] = useState<LiveAnswerState | null>(null)

  const conversationRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const abortRef = useRef<AbortController | null>(null)
  const canAsk = isAuthenticated && isVerified

  // Bring the latest question to the top of the screen so its answer reads downward from
  // there, rather than jumping to the end of a long answer.
  useEffect(() => {
    const questions = conversationRef.current?.querySelectorAll<HTMLElement>(
      '[data-chat-question]',
    )
    const latest = questions?.[questions.length - 1]
    if (typeof latest?.scrollIntoView === 'function') {
      const reduceMotion =
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches
      latest.scrollIntoView({
        behavior: reduceMotion ? 'auto' : 'smooth',
        block: 'start',
      })
    }
  }, [messages])

  // Leaving (sign-out, account switch) abandons any question still in flight.
  useEffect(() => () => abortRef.current?.abort(), [])

  const handleSend = async (messageText?: string) => {
    const textToSend = (messageText ?? inputValue).trim()
    if (!textToSend || isLoading || !canAsk) return

    const controller = new AbortController()
    abortRef.current = controller
    setMessages((prev) => [
      ...prev,
      { id: newId(), role: 'user', content: textToSend, timestamp: nowLabel() },
    ])
    setInputValue('')
    setIsLoading(true)

    const history = recentHistory(messages)
    setLive({ steps: [], text: '' })

    try {
      const response = await chatApi.streamMessage(
        { message: textToSend, history },
        {
          onStep: (tool) =>
            setLive(
              (prev) => prev && { ...prev, steps: [...prev.steps, tool] },
            ),
          onDelta: (text) =>
            setLive((prev) => prev && { ...prev, text: prev.text + text }),
          onReset: () => setLive((prev) => prev && { ...prev, text: '' }),
        },
        controller.signal,
      )
      setMessages((prev) => [
        ...prev,
        {
          id: newId(1),
          role: 'assistant',
          content: response.answer,
          status: response.status,
          as_of: response.as_of,
          tool_calls: response.tool_calls,
          citations: response.citations ?? [],
          usage: response.usage,
          correlation_id: response.correlation_id,
          timestamp: nowLabel(),
        },
      ])
    } catch (err: unknown) {
      const chatErr =
        err instanceof ChatApiError
          ? err
          : new ChatApiError(
              err instanceof Error
                ? err.message
                : 'An unexpected error occurred.',
            )
      const stopped = chatErr.code === 'cancelled'
      setMessages((prev) => [
        ...prev,
        {
          id: newId(1),
          role: 'assistant',
          content: chatErr.message,
          status: stopped ? 'stopped' : 'error',
          correlation_id: chatErr.correlationId,
          timestamp: nowLabel(),
          error: stopped ? undefined : chatErr.code,
        },
      ])
    } finally {
      if (abortRef.current === controller) abortRef.current = null
      setLive(null)
      setIsLoading(false)
      requestAnimationFrame(() =>
        textareaRef.current?.focus({ preventScroll: true }),
      )
    }
  }

  const handleStop = () => {
    abortRef.current?.abort()
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void handleSend()
    }
  }

  const placeholder = !isAuthenticated
    ? 'Try the demo or sign in to ask a question'
    : !isVerified
      ? 'Verify your email to start asking questions'
      : 'Ask about customer balances, invoices or policies…'

  return (
    <div className="flex min-h-[min(780px,calc(100dvh-8rem))] flex-col rounded-2xl border border-line bg-surface shadow-card">
      {/* Header */}
      <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3 sm:px-5">
        <div className="flex min-w-0 items-center gap-3">
          <span className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600 sm:flex">
            <MessageSquareText className="h-4.5 w-4.5" aria-hidden />
          </span>
          <div className="min-w-0">
            <h2 className="text-[15px] font-bold text-ink">Ask Orvian</h2>
            <p className="truncate text-xs text-ink-muted">
              Read-only data tools and cited policy documents
            </p>
          </div>
        </div>
        {messages.length > 0 && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setMessages([])}
            disabled={isLoading}
            title={
              isLoading
                ? 'Wait for the answer or stop it first'
                : 'Remove all messages from this conversation'
            }
            icon={<RotateCcw className="h-3.5 w-3.5" aria-hidden />}
          >
            Clear chat
          </Button>
        )}
      </div>

      {/* Conversation */}
      <div
        ref={conversationRef}
        className="flex-1 space-y-5 px-4 py-5 sm:px-5"
        aria-live="polite"
        aria-busy={isLoading}
      >
        {isAuthLoading && (
          <div
            role="status"
            className="flex items-center gap-2.5 rounded-xl bg-sand/70 px-4 py-3 text-sm text-ink-muted"
          >
            <Spinner className="text-brand-600" />
            Checking your session…
          </div>
        )}

        {!isAuthLoading && !isAuthenticated && (
          <div className="flex flex-col gap-4 rounded-2xl border border-brand-100 bg-brand-50 p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5">
            <div>
              <p className="text-[15px] font-semibold text-ink">
                Sign in to ask questions
              </p>
              <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">
                The demo account is read-only and holds synthetic invoices,
                customers and policy documents.
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap items-start gap-2">
              <TryDemoButton />
              <Button
                variant="secondary"
                size="sm"
                onClick={onOpenAuth}
                disabled={isAuthBusy}
                icon={<LogIn className="h-3.5 w-3.5" aria-hidden />}
              >
                Log in
              </Button>
            </div>
          </div>
        )}

        {isAuthenticated && !isVerified && (
          <div className="flex flex-col gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <KeyRound
                className="mt-0.5 h-5 w-5 shrink-0 text-amber-600"
                aria-hidden
              />
              <div>
                <p className="text-[15px] font-semibold text-amber-950">
                  Email verification required
                </p>
                <p className="mt-0.5 text-[13px] leading-relaxed text-amber-900">
                  Enter the 6-digit code from your email to start asking
                  questions.
                </p>
              </div>
            </div>
            <Button
              size="sm"
              onClick={onOpenOtp}
              className="self-start sm:self-auto"
            >
              Verify email
            </Button>
          </div>
        )}

        {isDemo && messages.length === 0 && (
          <p className="flex items-center gap-1.5 text-xs text-ink-muted">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" aria-hidden />
            You are using the shared read-only demo account. All data is
            synthetic.
          </p>
        )}

        {messages.length === 0 && (
          <div className="mx-auto max-w-2xl pt-2">
            <h3 className="text-lg font-bold tracking-tight text-ink">
              Ask business questions
            </h3>
            <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">
              Answers come only from allowlisted, read-only tools and retrieved
              policy excerpts. No model-generated SQL is ever executed.
            </p>
            <div className="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {SUGGESTED_QUESTIONS.map((question) => (
                <button
                  key={question}
                  type="button"
                  disabled={isLoading || isAuthLoading}
                  onClick={() => {
                    // Signed out or unverified: take the user to the step that unlocks it.
                    if (canAsk) void handleSend(question)
                    else if (isAuthenticated) onOpenOtp()
                    else onOpenAuth()
                  }}
                  className="cursor-pointer group rounded-xl border border-line bg-canvas p-3.5 text-left text-[13px] leading-snug text-ink-soft transition-colors hover:border-brand-200 hover:bg-brand-50 hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-line disabled:hover:bg-canvas"
                >
                  {question}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg) =>
          msg.role === 'user' ? (
            <div
              key={msg.id}
              data-chat-question
              className="flex scroll-mt-24 justify-end"
            >
              <div className="max-w-[88%] rounded-2xl rounded-br-md bg-ink px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap text-white sm:max-w-[80%]">
                {msg.content}
              </div>
            </div>
          ) : (
            <AssistantMessage key={msg.id} message={msg} />
          ),
        )}

        {live && <LiveAnswer live={live} />}
      </div>

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void handleSend()
        }}
        className="sticky bottom-0 z-10 rounded-b-2xl border-t border-line bg-surface p-3 sm:p-4"
      >
        <div className="relative">
          <label htmlFor="chat-input" className="sr-only">
            Your question
          </label>
          <textarea
            id="chat-input"
            ref={textareaRef}
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={!canAsk || isLoading}
            placeholder={placeholder}
            rows={2}
            maxLength={MAX_CHARS}
            className="block w-full resize-none rounded-xl border border-line-strong bg-surface py-3 pr-14 pl-3.5 text-[15px] leading-relaxed text-ink transition-colors placeholder:text-ink-faint/80 focus:border-brand-500 focus:ring-4 focus:ring-brand-500/15 focus:outline-none disabled:cursor-not-allowed disabled:bg-sand/50 sm:text-sm"
          />
          {isLoading ? (
            <button
              type="button"
              onClick={handleStop}
              className="cursor-pointer absolute right-2.5 bottom-2.5 flex h-9 w-9 items-center justify-center rounded-lg bg-ink text-white transition-colors hover:bg-ink-soft"
              aria-label="Stop answering"
              title="Stop answering"
            >
              <Square className="h-3.5 w-3.5 fill-current" aria-hidden />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!inputValue.trim() || !canAsk}
              className="cursor-pointer absolute right-2.5 bottom-2.5 flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white transition-colors hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-line-strong disabled:text-white"
              aria-label="Send message"
            >
              <ArrowUp className="h-4 w-4" aria-hidden />
            </button>
          )}
        </div>
        <div className="mt-1.5 flex justify-between gap-3 px-1 text-[11px] text-ink-faint">
          <span className="hidden sm:inline">
            Enter to send, Shift + Enter for a new line
          </span>
          <span
            className={cn(
              'ml-auto tabular-nums',
              inputValue.length > MAX_CHARS - 200 &&
                'font-semibold text-amber-700',
            )}
          >
            {inputValue.length} / {MAX_CHARS}
          </span>
        </div>
      </form>
    </div>
  )
}
