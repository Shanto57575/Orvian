import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ReactElement } from 'react'
import { AnswerDetails } from './chat/AnswerDetails'
import { ServerStatusBanner } from './ServerStatusBanner'
import { TryDemoButton } from './auth/TryDemoButton'
import { UserMenu } from './auth/UserMenu'
import { ApiError } from '../api/auth'
import { AuthContext, type AuthContextType } from '../context/auth-context'
import { formatCost, formatLatency } from '../lib/format'

function withProviders(ui: ReactElement, auth: Partial<AuthContextType> = {}) {
  const client = new QueryClient()
  const value: AuthContextType = {
    user: null,
    isLoading: false,
    isAuthenticated: false,
    isVerified: false,
    isDemo: false,
    isAuthBusy: false,
    login: vi.fn(),
    demoLogin: vi.fn(),
    register: vi.fn(),
    verifyOtp: vi.fn(),
    logout: vi.fn(),
    refetchUser: vi.fn(),
    ...auth,
  }
  return render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={value}>{ui}</AuthContext.Provider>
    </QueryClientProvider>,
  )
}

function mockHealth(ok: boolean) {
  return vi.spyOn(global, 'fetch').mockImplementation(() =>
    ok
      ? Promise.resolve(
          new Response(JSON.stringify({ status: 'healthy' }), {
            status: 200,
          }),
        )
      : Promise.reject(new TypeError('Failed to fetch')),
  )
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('AnswerDetails', () => {
  it('keeps model, speed, cost and request ID behind a closed Details toggle', () => {
    render(
      <AnswerDetails
        asOf="2026-12-09"
        correlationId="abc123def456"
        usage={{
          provider: 'groq',
          model: 'openai/gpt-oss-120b',
          input_tokens: 1200,
          output_tokens: 80,
          latency_ms: 2350,
          estimated_cost_usd: 0.00077,
        }}
      />,
    )
    const details = screen.getByText('Details').closest('details')
    expect(details).not.toHaveAttribute('open')
    expect(screen.getByText('Groq (openai/gpt-oss-120b)')).toBeInTheDocument()
    expect(screen.getByText('2.4 s')).toBeInTheDocument()
    expect(screen.getByText('$0.0008 at paid-plan prices')).toBeInTheDocument()
    expect(screen.getByText('Dec 9, 2026')).toBeInTheDocument()
    expect(screen.getByText('abc123def456')).toBeInTheDocument()
  })

  it('says the cost is unknown instead of showing $0', () => {
    render(
      <AnswerDetails
        usage={{
          provider: 'gemini',
          model: 'gemini-3.5-flash-lite',
          input_tokens: 10,
          output_tokens: 5,
          estimated_cost_usd: null,
        }}
      />,
    )
    expect(screen.getByText('Not available for this model')).toBeInTheDocument()
    expect(screen.queryByText(/\$0/)).not.toBeInTheDocument()
  })

  it('formats small values', () => {
    expect(formatLatency(850)).toBe('850 ms')
    expect(formatCost(0)).toBe('$0')
    expect(formatCost(0.00001)).toBe('<$0.0001')
    expect(formatCost(undefined)).toBeNull()
  })
})

describe('TryDemoButton', () => {
  it('signs in to the demo once the server is awake', async () => {
    mockHealth(true)
    const demoLogin = vi.fn().mockResolvedValue(undefined)
    withProviders(<TryDemoButton />, { demoLogin })
    const button = await screen.findByRole('button', { name: /try the demo/i })
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    await waitFor(() => expect(demoLogin).toHaveBeenCalledTimes(1))
  })

  it('shows the error when the demo is unavailable', async () => {
    mockHealth(true)
    const demoLogin = vi
      .fn()
      .mockRejectedValue(
        new Error('The demo is not set up on this server yet.'),
      )
    withProviders(<TryDemoButton />, { demoLogin })
    const button = await screen.findByRole('button', { name: /try the demo/i })
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    expect(await screen.findByRole('alert')).toHaveTextContent(/not set up/i)
  })
})

describe('ServerStatusBanner', () => {
  it('shows a waking state while health checks fail', async () => {
    mockHealth(false)
    withProviders(<ServerStatusBanner />)
    expect(await screen.findByText(/waking server/i)).toBeInTheDocument()
  })

  it('renders nothing when the server is online', async () => {
    const fetchSpy = mockHealth(true)
    const { container } = withProviders(<ServerStatusBanner />)
    await waitFor(() => expect(fetchSpy).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('explains a 404 instead of showing "Not Found"', async () => {
    mockHealth(true)
    const demoLogin = vi
      .fn()
      .mockRejectedValue(new ApiError('Not Found', 404, 'Not Found'))
    withProviders(<TryDemoButton />, { demoLogin })
    const button = await screen.findByRole('button', { name: /try the demo/i })
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The demo is not enabled on this server.',
    )
  })

  it('stays disabled while another sign-in is running', async () => {
    mockHealth(true)
    const demoLogin = vi.fn()
    withProviders(<TryDemoButton />, { demoLogin, isAuthBusy: true })
    const button = await screen.findByRole('button', { name: /try the demo/i })
    await new Promise((r) => setTimeout(r, 20))
    expect(button).toBeDisabled()
    fireEvent.click(button)
    expect(demoLogin).not.toHaveBeenCalled()
  })
})

describe('UserMenu', () => {
  it('offers a single sign-out that ends only this session', async () => {
    const logout = vi.fn().mockResolvedValue(undefined)
    withProviders(<UserMenu />, {
      user: {
        id: 'u1',
        email: 'ana@example.com',
        full_name: 'Ana Lee',
        is_active: true,
        is_verified: true,
        role: 'user',
        auth_provider: 'local',
        created_at: '2026-12-01T00:00:00Z',
      },
      isAuthenticated: true,
      isVerified: true,
      logout,
    })

    fireEvent.click(screen.getByRole('button', { name: /account menu/i }))
    expect(screen.queryByText(/all devices/i)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /^sign out$/i }))
    await waitFor(() => expect(logout).toHaveBeenCalledTimes(1))
  })
})
