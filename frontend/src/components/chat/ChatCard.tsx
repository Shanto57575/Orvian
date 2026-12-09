import { useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  ArrowUp,
  CheckCircle2,
  Database,
  Loader2,
  Mail,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import { chatApi, ChatApiError } from '../../api/chat'
import { useAuth } from '../../context/useAuth'
import type { ChatMessageItem } from '../../types/chat'
import { TryDemoButton } from '../auth/TryDemoButton'
import { AnswerMeta } from './AnswerMeta'
import { CitationList } from './CitationList'
import { ToolTraceCard } from './ToolTraceCard'

const SUGGESTED_QUESTIONS = [
  'What was invoiced revenue and collected cash in September 2026?',
  'Which invoices are currently overdue and by how many days?',
  'Which overdue invoices breach company collections policy and what tier applies?',
  'What is our policy on accepting cryptocurrency for pet insurance claims?',
]

interface ChatCardProps {
  onOpenAuth: () => void
  onOpenOtp: () => void
}

function newId(offset = 0): string {
  return typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : String(Date.now() + offset)
}

function nowLabel(): string {
  return new Date().toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

function StatusBadge({ status }: { status?: string }) {
  const base =
    'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold'
  switch (status) {
    case 'ok':
      return (
        <span
          className={`${base} border-emerald-200 bg-emerald-50 text-emerald-700`}
        >
          <CheckCircle2 className="h-3 w-3" />
          Grounded answer
        </span>
      )
    case 'no_data':
      return (
        <span className={`${base} border-blue-200 bg-blue-50 text-blue-700`}>
          <Database className="h-3 w-3" />
          No data
        </span>
      )
    case 'limit_reached':
      return (
        <span className={`${base} border-amber-200 bg-amber-50 text-amber-700`}>
          <AlertCircle className="h-3 w-3" />
          Stopped at lookup limit
        </span>
      )
    case 'ungrounded':
      return (
        <span
          className={`${base} border-purple-200 bg-purple-50 text-purple-700`}
        >
          <ShieldAlert className="h-3 w-3" />
          Abstained: unsupported
        </span>
      )
    case 'error':
      return (
        <span className={`${base} border-rose-200 bg-rose-50 text-rose-700`}>
          <AlertCircle className="h-3 w-3" />
          Error
        </span>
      )
    default:
      return null
  }
}

export function ChatCard({ onOpenAuth, onOpenOtp }: ChatCardProps) {
  const { isAuthenticated, isVerified, isDemo } = useAuth()
  const [messages, setMessages] = useState<ChatMessageItem[]>([])
  const [inputValue, setInputValue] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [apiError, setApiError] = useState<{
    message: string
    code?: string
    correlationId?: string
  } | null>(null)

  const messagesEndRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const canAsk = isAuthenticated && isVerified

  useEffect(() => {
    if (
      messages.length > 0 &&
      typeof messagesEndRef.current?.scrollIntoView === 'function'
    ) {
      messagesEndRef.current.scrollIntoView({ behavior: 'smooth' })
    }
  }, [messages, isLoading])

  const handleSend = async (messageText?: string) => {
    const textToSend = (messageText ?? inputValue).trim()
    if (!textToSend || isLoading) return

    setApiError(null)
    setMessages((prev) => [
      ...prev,
      { id: newId(), role: 'user', content: textToSend, timestamp: nowLabel() },
    ])
    setInputValue('')
    setIsLoading(true)

    try {
      const response = await chatApi.sendMessage({ message: textToSend })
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
      setApiError({
        message: chatErr.message,
        code: chatErr.code,
        correlationId: chatErr.correlationId,
      })
      setMessages((prev) => [
        ...prev,
        {
          id: newId(1),
          role: 'assistant',
          content: chatErr.message,
          status: 'error',
          correlation_id: chatErr.correlationId,
          timestamp: nowLabel(),
          error: chatErr.code,
        },
      ])
    } finally {
      setIsLoading(false)
      textareaRef.current?.focus()
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void handleSend()
    }
  }

  return (
    <div className="flex h-[min(760px,calc(100vh-10rem))] min-h-[520px] flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      {/* Header */}
      <div className="flex items-center justify-between gap-4 border-b border-slate-100 px-5 py-3.5">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-900">Ask Orvian</h2>
          <p className="truncate text-xs text-slate-500">
            Read-only database tools + cited policy documents. If the evidence
            is missing, it says so.
          </p>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={() => {
              setMessages([])
              setApiError(null)
            }}
            className="cursor-pointer inline-flex shrink-0 items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
            title="Reset conversation history"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span>Clear chat</span>
          </button>
        )}
      </div>

      {/* Conversation */}
      <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5">
        {!isAuthenticated && (
          <div className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-700 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm font-semibold text-slate-900">
                Sign in to ask questions
              </p>
              <p className="mt-0.5 leading-relaxed">
                The demo account is read-only and holds synthetic invoices,
                customers and policy documents.
              </p>
            </div>
            <div className="flex shrink-0 items-start gap-2">
              <TryDemoButton />
              <button
                type="button"
                onClick={onOpenAuth}
                className="cursor-pointer rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
              >
                Log in
              </button>
            </div>
          </div>
        )}

        {isAuthenticated && !isVerified && (
          <div className="flex items-start justify-between gap-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
            <div className="flex items-start gap-3">
              <Mail className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
              <div>
                <p className="text-sm font-semibold text-amber-950">
                  Email Verification Required
                </p>
                <p className="mt-0.5 leading-relaxed text-amber-800">
                  Enter the 6-digit code from your email to start asking
                  questions.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={onOpenOtp}
              className="cursor-pointer shrink-0 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-amber-700"
            >
              Verify Email
            </button>
          </div>
        )}

        {isDemo && messages.length === 0 && (
          <p className="flex items-center gap-1.5 text-[11px] text-slate-500">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
            You are using the shared read-only demo account. All data is
            synthetic.
          </p>
        )}

        {messages.length === 0 && (
          <div className="mx-auto max-w-2xl pt-4">
            <h3 className="text-base font-semibold text-slate-900">
              Ask Business Questions
            </h3>
            <p className="mt-1 text-xs leading-relaxed text-slate-500">
              Answers come only from allowlisted, read-only tools and retrieved
              policy excerpts. No model-generated SQL is ever executed.
            </p>
            <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
              {SUGGESTED_QUESTIONS.map((question) => (
                <button
                  key={question}
                  type="button"
                  disabled={!canAsk || isLoading}
                  onClick={() => void handleSend(question)}
                  className="cursor-pointer rounded-xl border border-slate-200 bg-white p-3 text-left text-xs leading-snug text-slate-700 transition hover:border-slate-400 hover:bg-slate-50 disabled:pointer-events-none disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {question}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg) =>
          msg.role === 'user' ? (
            <div key={msg.id} className="flex justify-end">
              <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-slate-900 px-4 py-2.5 text-sm text-white">
                {msg.content}
              </div>
            </div>
          ) : (
            <article
              key={msg.id}
              className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4"
            >
              <div className="flex items-center justify-between gap-2">
                <StatusBadge status={msg.status} />
                <span className="font-mono text-[10px] text-slate-400">
                  {msg.timestamp}
                </span>
              </div>

              <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
                {msg.content}
              </div>

              {msg.citations && msg.citations.length > 0 && (
                <CitationList citations={msg.citations} />
              )}

              {msg.tool_calls && msg.tool_calls.length > 0 && (
                <details className="group border-t border-slate-100 pt-2">
                  <summary className="cursor-pointer select-none text-[11px] font-medium text-slate-500 hover:text-slate-800">
                    Tool calls ({msg.tool_calls.length})
                  </summary>
                  <div className="mt-2 space-y-1.5">
                    {msg.tool_calls.map((trace, idx) => (
                      <ToolTraceCard
                        key={`${trace.name}-${idx}`}
                        trace={trace}
                      />
                    ))}
                  </div>
                </details>
              )}

              {msg.usage && (
                <div className="border-t border-slate-100 pt-2">
                  <AnswerMeta usage={msg.usage} />
                </div>
              )}
            </article>
          ),
        )}

        {isLoading && (
          <div className="flex items-center gap-2.5 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" />
            <span>Looking up the data and policies…</span>
          </div>
        )}

        {apiError && (
          <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <div>
              <p className="font-semibold text-rose-950">
                Query Failed: {apiError.code || 'Error'}
              </p>
              <p className="mt-0.5 text-rose-800">{apiError.message}</p>
              {apiError.correlationId && (
                <p className="mt-1 font-mono text-[10px] text-rose-600">
                  Request ID: {apiError.correlationId}
                </p>
              )}
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void handleSend()
        }}
        className="border-t border-slate-100 p-3"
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
            placeholder={
              !isAuthenticated
                ? 'Try the demo or sign in to ask business questions...'
                : !isVerified
                  ? 'Email verification required before sending queries...'
                  : 'Ask about customer balances, invoices, collected revenue, or company policies...'
            }
            rows={2}
            maxLength={2000}
            className="w-full resize-none rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 pr-14 text-sm text-slate-900 transition placeholder:text-slate-400 focus:border-slate-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-slate-200 disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={!inputValue.trim() || !canAsk || isLoading}
            className="cursor-pointer absolute bottom-3 right-2.5 flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-white transition hover:bg-slate-700 disabled:opacity-30 disabled:cursor-not-allowed"
            aria-label="Send message"
          >
            {isLoading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ArrowUp className="h-4 w-4" />
            )}
          </button>
        </div>
        <div className="mt-1 flex justify-between px-1 text-[11px] text-slate-400">
          <span>Enter to send · Shift + Enter for a new line</span>
          <span
            className={
              inputValue.length > 1800 ? 'font-semibold text-amber-600' : ''
            }
          >
            {inputValue.length} / 2000
          </span>
        </div>
      </form>
    </div>
  )
}
