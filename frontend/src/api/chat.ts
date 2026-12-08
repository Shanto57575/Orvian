import { ApiError, apiRequest } from './auth'
import type { ChatRequest, ChatResponse } from '../types/chat'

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

/** Map any failure from `apiRequest` to a user-facing ChatApiError (never raw JSON). */
export function toChatApiError(err: unknown): ChatApiError {
  if (err instanceof ChatApiError) return err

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

export const chatApi = {
  async sendMessage(request: ChatRequest): Promise<ChatResponse> {
    try {
      return await apiRequest<ChatResponse>('/api/v1/chat', {
        method: 'POST',
        body: JSON.stringify(request),
      })
    } catch (err: unknown) {
      throw toChatApiError(err)
    }
  },
}
