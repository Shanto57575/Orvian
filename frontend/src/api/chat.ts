import { ApiError, apiFetch } from './auth'
import type { ChatRequest, ChatResponse, ChatStreamEvent } from '../types/chat'

export class ChatApiError extends Error {
  code: string
  correlationId?: string

  constructor(message: string, code = 'unknown_error', correlationId?: string) {
    super(message)
    this.name = 'ChatApiError'
    this.code = code
    this.correlationId = correlationId
  }
}

interface StructuredDetail {
  code?: unknown
  message?: unknown
  correlation_id?: unknown
}

function isAbortError(err: unknown): boolean {
  return (
    typeof err === 'object' &&
    err !== null &&
    (err as { name?: unknown }).name === 'AbortError'
  )
}

/** Map any failure from `apiRequest` to a user-facing ChatApiError (never raw JSON). */
export function toChatApiError(err: unknown): ChatApiError {
  if (err instanceof ChatApiError) return err

  if (isAbortError(err)) {
    return new ChatApiError('You stopped this question.', 'cancelled')
  }

  if (err instanceof ApiError) {
    const detail = err.detail
    if (detail && typeof detail === 'object') {
      const d = detail as StructuredDetail
      if (typeof d.message === 'string') {
        return new ChatApiError(
          d.message,
          typeof d.code === 'string' ? d.code : 'error',
          typeof d.correlation_id === 'string' ? d.correlation_id : undefined,
        )
      }
    }
    switch (err.status) {
      case 401:
        return new ChatApiError(
          'Authentication required. Please sign in.',
          'unauthorized',
        )
      case 403:
        if (
          typeof err.detail === 'string' &&
          err.detail.startsWith('CSRF validation failed')
        ) {
          return new ChatApiError(
            'Your session security check failed. Refresh the page and try again.',
            'csrf_failed',
          )
        }
        return new ChatApiError(
          'Email verification required before accessing business data.',
          'verification_required',
        )
      case 429:
        return new ChatApiError(
          'Rate limit exceeded. Please wait a minute before trying again.',
          'rate_limited',
        )
      case 404:
        return new ChatApiError(
          'The assistant is not available on this server yet.',
          'not_found',
        )
      default:
        if (err.status >= 500) {
          return new ChatApiError(
            'The server is unavailable or waking up. Please try again shortly.',
            'server_unavailable',
          )
        }
        return new ChatApiError(err.message, 'error')
    }
  }

  if (err instanceof TypeError) {
    // fetch() rejects with TypeError on network failure.
    return new ChatApiError(
      'Cannot reach the server. Check your connection and try again.',
      'network_error',
    )
  }

  return new ChatApiError(
    'An unexpected error occurred while communicating with the assistant.',
  )
}

export interface ChatStreamHandlers {
  /** A data lookup started (tool name, e.g. `get_revenue_summary`). */
  onStep?: (tool: string) => void
  /** More answer text. Only sent once the server knows it will not withhold the answer. */
  onDelta?: (text: string) => void
  /** Discard the text streamed so far (it was a preamble to more lookups). */
  onReset?: () => void
}

function parseEvent(block: string): ChatStreamEvent | null {
  const data = block
    .split('\n')
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).trimStart())
    .join('\n')
  if (!data) return null
  try {
    return JSON.parse(data) as ChatStreamEvent
  } catch {
    return null
  }
}

export const chatApi = {
  /**
   * Ask a question and receive the answer as it is produced. Resolves to the verified
   * answer, which replaces anything streamed. Pass `signal` to let the user stop it.
   */
  async streamMessage(
    request: ChatRequest,
    handlers: ChatStreamHandlers = {},
    signal?: AbortSignal,
  ): Promise<ChatResponse> {
    try {
      const response = await apiFetch('/api/v1/chat/stream', {
        method: 'POST',
        body: JSON.stringify(request),
        headers: { Accept: 'text/event-stream' },
        signal,
      })
      if (!response.body) {
        throw new ChatApiError(
          'This browser cannot receive streamed answers.',
          'stream_unsupported',
        )
      }
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
        let boundary = buffer.indexOf('\n\n')
        while (boundary !== -1) {
          const event = parseEvent(buffer.slice(0, boundary))
          buffer = buffer.slice(boundary + 2)
          boundary = buffer.indexOf('\n\n')
          if (!event) continue
          switch (event.type) {
            case 'step':
              handlers.onStep?.(event.tool)
              break
            case 'delta':
              handlers.onDelta?.(event.text)
              break
            case 'reset':
              handlers.onReset?.()
              break
            case 'final':
              void reader.cancel().catch(() => undefined)
              return event.response
            case 'error':
              throw new ChatApiError(
                event.message,
                event.code,
                event.correlation_id,
              )
          }
        }
      }
      throw new ChatApiError(
        'The answer was cut off before it finished. Please try again.',
        'stream_incomplete',
      )
    } catch (err: unknown) {
      throw toChatApiError(err)
    }
  },
}
