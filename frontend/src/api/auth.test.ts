import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiRequest } from './auth'

type FetchMock = ReturnType<typeof mockFetch>

function mockFetch() {
  const fetchMock = vi.fn(
    async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response('{}', { status: 200 }),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function lastInit(fetchMock: FetchMock): RequestInit {
  return fetchMock.mock.calls.at(-1)?.[1] ?? {}
}

function lastHeaders(fetchMock: FetchMock): Headers {
  return new Headers(lastInit(fetchMock).headers)
}

describe('apiRequest security headers', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    document.cookie =
      'orvian_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'
  })

  it('marks every request as a script request and sends cookies', async () => {
    const fetchMock = mockFetch()

    await apiRequest('/api/v1/auth/demo-login', { method: 'POST' })

    expect(lastHeaders(fetchMock).get('X-Requested-With')).toBe(
      'XMLHttpRequest',
    )
    expect(lastInit(fetchMock).credentials).toBe('include')
  })

  it('echoes the CSRF cookie on state-changing requests only', async () => {
    document.cookie = 'orvian_csrf=tok%2Den; path=/'
    const fetchMock = mockFetch()

    await apiRequest('/api/v1/auth/logout', { method: 'POST' })
    expect(lastHeaders(fetchMock).get('X-CSRF-Token')).toBe('tok-en')

    await apiRequest('/api/v1/auth/me')
    expect(lastHeaders(fetchMock).has('X-CSRF-Token')).toBe(false)
  })
})
