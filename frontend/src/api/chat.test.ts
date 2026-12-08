import { describe, expect, it } from 'vitest'
import { ApiError } from './auth'
import { ChatApiError, toChatApiError } from './chat'

describe('toChatApiError', () => {
  it('uses the structured detail message instead of raw JSON', () => {
    const err = toChatApiError(
      new ApiError('ignored', 502, {
        code: 'llm_unavailable',
        message: 'The AI provider is temporarily unavailable.',
        correlation_id: 'abc12345',
      }),
    )
    expect(err).toBeInstanceOf(ChatApiError)
    expect(err.message).toBe('The AI provider is temporarily unavailable.')
    expect(err.code).toBe('llm_unavailable')
    expect(err.correlationId).toBe('abc12345')
    expect(err.message).not.toContain('{')
  })

  it.each([
    [401, 'unauthorized'],
    [403, 'verification_required'],
    [404, 'not_found'],
    [429, 'rate_limited'],
    [503, 'server_unavailable'],
  ])('maps HTTP %i to %s', (status, code) => {
    expect(toChatApiError(new ApiError('x', status, undefined)).code).toBe(code)
  })

  it('maps network failures', () => {
    expect(toChatApiError(new TypeError('Failed to fetch')).code).toBe(
      'network_error',
    )
  })

  it('passes ChatApiError through unchanged', () => {
    const original = new ChatApiError('m', 'c')
    expect(toChatApiError(original)).toBe(original)
  })
})
