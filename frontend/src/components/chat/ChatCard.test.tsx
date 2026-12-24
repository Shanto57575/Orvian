import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatCard } from './ChatCard'
import { chatApi, ChatApiError } from '../../api/chat'
import { companyApi } from '../../api/company'
import { AuthContext } from '../../context/auth-context'
import { demoCompany } from '../../test/fixtures'
import type { User } from '../../types/auth'

const mockVerifiedUser: User = {
  id: 'user-123',
  email: 'analyst@example.com',
  is_active: true,
  is_verified: true,
  role: 'user',
  auth_provider: 'local',
  created_at: new Date().toISOString(),
}

const mockUnverifiedUser: User = {
  ...mockVerifiedUser,
  email: 'unverified@example.com',
  is_verified: false,
}

function renderWithAuth(
  ui: React.ReactElement,
  authValues: {
    user: User | null
    isAuthenticated: boolean
    isVerified: boolean
  },
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  vi.spyOn(companyApi, 'get').mockResolvedValue(demoCompany)
  client.setQueryData(['company', authValues.user?.id], demoCompany)
  return render(
    <QueryClientProvider client={client}>
      <AuthContext
        value={{
          user: authValues.user,
          isAuthenticated: authValues.isAuthenticated,
          isVerified: authValues.isVerified,
          isDemo: authValues.user?.role === 'demo',
          isLoading: false,
          isAuthBusy: false,
          login: vi.fn(),
          demoLogin: vi.fn(),
          logout: vi.fn(),
          register: vi.fn(),
          verifyOtp: vi.fn(),
          refetchUser: vi.fn(),
        }}
      >
        {ui}
      </AuthContext>
    </QueryClientProvider>,
  )
}

describe('ChatCard AI Operations Analyst', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('renders header and suggestions when empty', () => {
    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    expect(screen.getByText('Ask Orvian')).toBeInTheDocument()
    expect(screen.getByText('Ask business questions')).toBeInTheDocument()
    expect(
      screen.getByText(
        /What was invoiced revenue and collected cash in September 2026\?/i,
      ),
    ).toBeInTheDocument()
  })

  it('displays authentication required banner when not authenticated', () => {
    const onOpenAuth = vi.fn()
    renderWithAuth(<ChatCard onOpenAuth={onOpenAuth} onOpenOtp={vi.fn()} />, {
      user: null,
      isAuthenticated: false,
      isVerified: false,
    })

    expect(screen.getByText('Sign in to ask questions')).toBeInTheDocument()
    const logInBtn = screen.getByRole('button', { name: /^log in$/i })
    fireEvent.click(logInBtn)
    expect(onOpenAuth).toHaveBeenCalledExactlyOnceWith('login')
  })

  it.each([
    ['signed out', null],
    ['in the demo', { ...mockVerifiedUser, role: 'demo' as const }],
  ])('offers a free account for your own data when %s', (_, user) => {
    const onOpenAuth = vi.fn()
    renderWithAuth(<ChatCard onOpenAuth={onOpenAuth} onOpenOtp={vi.fn()} />, {
      user,
      isAuthenticated: user !== null,
      isVerified: user !== null,
    })

    expect(screen.getByText(/want to use your own data\?/i)).toHaveTextContent(
      'Want to use your own data? Create a free account, add your company and import a CSV.',
    )
    fireEvent.click(
      screen.getByRole('button', { name: /create a free account/i }),
    )
    expect(onOpenAuth).toHaveBeenCalledExactlyOnceWith('register')
  })

  it('does not offer a free account to a signed-in member', () => {
    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    expect(screen.queryByText(/want to use your own data/i)).toBeNull()
  })

  it('displays email verification required banner when user is not verified', () => {
    const onOpenOtp = vi.fn()
    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={onOpenOtp} />, {
      user: mockUnverifiedUser,
      isAuthenticated: true,
      isVerified: false,
    })

    expect(screen.getByText('Email verification required')).toBeInTheDocument()
    const verifyBtn = screen.getByRole('button', { name: /^verify email$/i })
    fireEvent.click(verifyBtn)
    expect(onOpenOtp).toHaveBeenCalledTimes(1)
  })

  it('submits a question via input, displays user bubble, assistant answer, and tool traces', async () => {
    vi.spyOn(chatApi, 'streamMessage').mockResolvedValueOnce({
      answer:
        'In September 2026, total invoiced revenue was USD 1,550.00 and collected was USD 1,000.00.',
      status: 'ok',
      as_of: '2026-10-22',
      correlation_id: 'corr-12345678',
      tool_calls: [
        {
          name: 'get_revenue_summary',
          ok: true,
          arguments: { start_date: '2026-09-01', end_date: '2026-09-30' },
          result: {
            period_start: '2026-09-01',
            period_end: '2026-09-30',
            has_data: true,
            definitions: 'invoiced = non-void invoices by issue date',
            totals: [
              {
                currency: 'USD',
                invoiced: '1550.00',
                collected: '1000.00',
                invoice_count: 3,
                payment_count: 2,
              },
            ],
          },
        },
      ],
      usage: { model: 'gpt-4o-mini', input_tokens: 150, output_tokens: 45 },
    })

    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    const textarea = screen.getByPlaceholderText(/Ask about customer balances/i)
    fireEvent.change(textarea, {
      target: { value: 'What was our revenue in September?' },
    })

    const sendBtn = screen.getByRole('button', { name: /send message/i })
    fireEvent.click(sendBtn)

    // User message shown
    expect(
      screen.getByText('What was our revenue in September?'),
    ).toBeInTheDocument()

    // Await assistant answer
    await waitFor(() => {
      expect(
        screen.getByText(/total invoiced revenue was USD 1,550.00/i),
      ).toBeInTheDocument()
    })

    // A normal answer carries no status badge; what it is based on is shown in plain words.
    expect(screen.queryByText(/grounded/i)).not.toBeInTheDocument()
    expect(screen.getByText('Based on')).toBeInTheDocument()
    expect(
      screen.getByText(
        'Invoiced 1,550.00 USD (3 invoices) · Collected 1,000.00 USD (2 payments)',
      ),
    ).toBeInTheDocument()
    const source = screen.getByRole('button', {
      name: /invoices and payments/i,
    })
    expect(source).toHaveTextContent('Sep 1, 2026 – Sep 30, 2026')
    fireEvent.click(source)
    expect(
      screen.getByText(/non-void invoices by issue date/),
    ).toBeInTheDocument()

    // Technical details stay behind a closed toggle.
    expect(screen.getByText('Details').closest('details')).not.toHaveAttribute(
      'open',
    )
    expect(screen.queryByText(/Validated Parameters/)).not.toBeInTheDocument()
  })

  it('displays verified policy citations and expands source excerpt on click', async () => {
    vi.spyOn(chatApi, 'streamMessage').mockResolvedValueOnce({
      answer:
        'Invoice INV-A5 is in Tier 4 (90+ days overdue) [DOC-COLLECTIONS#C04].',
      status: 'ok',
      as_of: '2026-10-22',
      correlation_id: 'corr-hybrid-001',
      tool_calls: [
        {
          name: 'search_policy_documents',
          ok: true,
          arguments: { query: 'collections tier 4', category: 'collections' },
          result: { has_evidence: true, returned: 1 },
        },
      ],
      citations: [
        {
          citation_id: 'DOC-COLLECTIONS#C04',
          doc_key: 'DOC-COLLECTIONS',
          document_title:
            'Accounts Receivable Collections & Escalation Standard Operating Procedure',
          category: 'collections',
          version: 'v1.4',
          effective_date: '2026-02-01',
          section_title: 'Section 4: Tier 4 (90+ Days Overdue)',
          page_number: 2,
          similarity_score: 0.91,
          excerpt:
            'Any open invoice exceeding 90 calendar days overdue is in Severe Delinquency (Tier 4).',
        },
      ],
      usage: { model: 'gpt-4o-mini', input_tokens: 450, output_tokens: 60 },
    })

    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    const textarea = screen.getByPlaceholderText(/Ask about customer balances/i)
    fireEvent.change(textarea, {
      target: { value: 'Which overdue invoices violate collections policy?' },
    })
    fireEvent.click(screen.getByRole('button', { name: /send message/i }))

    // The raw tag becomes a numbered marker that opens the matching source.
    const marker = await screen.findByRole('button', {
      name: 'Show policy source 1',
    })
    expect(screen.queryByText(/DOC-COLLECTIONS#C04/)).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /Section 4: Tier 4/ }),
    ).toHaveAttribute('aria-expanded', 'false')

    fireEvent.click(marker)

    expect(
      screen.getByRole('button', { name: /Section 4: Tier 4/ }),
    ).toHaveAttribute('aria-expanded', 'true')
    expect(
      screen.getByText(/Any open invoice exceeding 90 calendar days overdue/i),
    ).toBeInTheDocument()
  })

  it('submits a suggested question directly when clicked', async () => {
    vi.spyOn(chatApi, 'streamMessage').mockResolvedValueOnce({
      answer: 'Overdue invoices found: 2 invoices totaling USD 463.45.',
      status: 'ok',
      as_of: '2026-10-22',
      correlation_id: 'corr-87654321',
      tool_calls: [
        {
          name: 'list_unpaid_invoices',
          ok: true,
          arguments: { overdue_only: true },
          result: { total_matching: 2, returned: 2, overdue_only: true },
        },
      ],
      usage: { model: 'gpt-4o-mini', input_tokens: 120, output_tokens: 30 },
    })

    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    const suggestionBtn = screen.getByRole('button', {
      name: /Which invoices are currently overdue and by how many days\?/i,
    })
    fireEvent.click(suggestionBtn)

    await waitFor(() => {
      expect(
        screen.getByText(/Overdue invoices found: 2 invoices/i),
      ).toBeInTheDocument()
    })
    expect(screen.getByText('Overdue invoices')).toBeInTheDocument()
    expect(screen.getByText('2 invoices')).toBeInTheDocument()
  })

  it('handles LLM not configured (503) error and displays helpful error banner', async () => {
    vi.spyOn(chatApi, 'streamMessage').mockRejectedValueOnce(
      new ChatApiError(
        'The AI assistant is not configured on this server (OPENAI_API_KEY is missing).',
        'llm_not_configured',
        'corr-err-999',
      ),
    )

    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    const textarea = screen.getByPlaceholderText(/Ask about customer balances/i)
    fireEvent.change(textarea, { target: { value: 'How much revenue?' } })

    const sendBtn = screen.getByRole('button', { name: /send message/i })
    fireEvent.click(sendBtn)

    await waitFor(() => {
      expect(
        screen.getAllByText(/OPENAI_API_KEY is missing/i).length,
      ).toBeGreaterThan(0)
    })
    expect(screen.getByText(/Request ID: corr-err-999/i)).toBeInTheDocument()
  })

  it('allows clearing conversation history', async () => {
    vi.spyOn(chatApi, 'streamMessage').mockResolvedValueOnce({
      answer: 'Trend is positive.',
      status: 'ok',
      as_of: '2026-10-22',
      correlation_id: 'corr-trend-1',
      tool_calls: [],
      usage: null,
    })

    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    const textarea = screen.getByPlaceholderText(/Ask about customer balances/i)
    fireEvent.change(textarea, { target: { value: 'Show trend' } })
    fireEvent.click(screen.getByRole('button', { name: /send message/i }))

    await waitFor(() => {
      expect(screen.getByText('Trend is positive.')).toBeInTheDocument()
    })

    const clearBtn = screen.getByRole('button', { name: /new chat/i })
    fireEvent.click(clearBtn)

    expect(screen.queryByText('Trend is positive.')).not.toBeInTheDocument()
    expect(screen.getByText('Ask business questions')).toBeInTheDocument()
  })

  it('locks conflicting actions while answering and Stop cancels the request', async () => {
    let seenSignal: AbortSignal | undefined
    vi.spyOn(chatApi, 'streamMessage').mockImplementation(
      (_req, _handlers, signal) =>
        new Promise((_resolve, reject) => {
          seenSignal = signal
          signal?.addEventListener('abort', () =>
            reject(new ChatApiError('You stopped this question.', 'cancelled')),
          )
        }),
    )

    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    const textarea = screen.getByPlaceholderText(/Ask about customer balances/i)
    fireEvent.change(textarea, { target: { value: 'Slow question' } })
    fireEvent.click(screen.getByRole('button', { name: /send message/i }))

    // While the answer is pending: input, New chat and Send are unavailable; Stop is shown.
    const stopBtn = await screen.findByRole('button', {
      name: /stop answering/i,
    })
    expect(textarea).toBeDisabled()
    expect(screen.getByRole('button', { name: /new chat/i })).toBeDisabled()
    expect(
      screen.queryByRole('button', { name: /send message/i }),
    ).not.toBeInTheDocument()

    fireEvent.click(stopBtn)

    await waitFor(() => {
      expect(screen.getByText('You stopped this question.')).toBeInTheDocument()
    })
    expect(seenSignal?.aborted).toBe(true)
    expect(screen.getByText('Stopped')).toBeInTheDocument()
    expect(screen.queryByText(/^Error$/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /new chat/i })).toBeEnabled()
    expect(textarea).toBeEnabled()
  })

  it('shows one error in the thread, not a second banner', async () => {
    vi.spyOn(chatApi, 'streamMessage').mockRejectedValueOnce(
      new ChatApiError('Rate limit exceeded.', 'rate_limited', 'corr-1'),
    )
    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })
    fireEvent.change(
      screen.getByPlaceholderText(/Ask about customer balances/i),
      { target: { value: 'hi' } },
    )
    fireEvent.click(screen.getByRole('button', { name: /send message/i }))
    await waitFor(() => {
      expect(screen.getAllByText('Rate limit exceeded.')).toHaveLength(1)
    })
  })

  it('sends signed-out visitors to sign in from a suggested question', () => {
    const onOpenAuth = vi.fn()
    const send = vi.spyOn(chatApi, 'streamMessage')
    renderWithAuth(<ChatCard onOpenAuth={onOpenAuth} onOpenOtp={vi.fn()} />, {
      user: null,
      isAuthenticated: false,
      isVerified: false,
    })
    fireEvent.click(
      screen.getByRole('button', {
        name: /which invoices are currently overdue/i,
      }),
    )
    expect(onOpenAuth).toHaveBeenCalledTimes(1)
    expect(send).not.toHaveBeenCalled()
  })

  it('scrolls with the page and brings the latest question to the top', async () => {
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    vi.spyOn(chatApi, 'streamMessage').mockResolvedValueOnce({
      answer: 'Two invoices are overdue.',
      status: 'ok',
      as_of: '2026-10-22',
      correlation_id: 'corr-scroll',
      tool_calls: [],
    })

    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })

    // A scroll box nested in the scrolling page traps the mouse wheel.
    const conversation = document.querySelector('[aria-live="polite"]')
    expect(conversation).not.toHaveClass('overflow-y-auto')
    expect(conversation).not.toHaveClass('overscroll-contain')

    fireEvent.change(screen.getByLabelText('Your question'), {
      target: { value: 'Which invoices are overdue?' },
    })
    fireEvent.click(screen.getByRole('button', { name: /send/i }))

    await screen.findByText('Two invoices are overdue.')
    const question = screen
      .getByText('Which invoices are overdue?')
      .closest('[data-chat-question]')
    expect(question).not.toBeNull()
    expect(scrollIntoView.mock.contexts.at(-1)).toBe(question)
    expect(scrollIntoView).toHaveBeenLastCalledWith(
      expect.objectContaining({ block: 'start' }),
    )
  })

  it('streams the answer as it arrives, then shows the checked answer', async () => {
    let finish: (
      value: Awaited<ReturnType<typeof chatApi.streamMessage>>,
    ) => void = () => undefined
    vi.spyOn(chatApi, 'streamMessage').mockImplementation(
      (_req, handlers) =>
        new Promise((resolve) => {
          finish = resolve
          handlers?.onStep?.('list_unpaid_invoices')
        }),
    )
    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })
    fireEvent.change(screen.getByLabelText('Your question'), {
      target: { value: 'Which invoices are overdue?' },
    })
    fireEvent.click(screen.getByRole('button', { name: /send message/i }))

    expect(
      await screen.findByText('Checking unpaid invoices…'),
    ).toBeInTheDocument()

    const handlers = vi.mocked(chatApi.streamMessage).mock.calls[0]?.[1]
    act(() => handlers?.onDelta?.('Two invoices are **overdue**'))
    expect(screen.getByText('overdue').tagName).toBe('STRONG')
    expect(screen.getByText('Writing the answer…')).toBeInTheDocument()

    act(() =>
      finish({
        answer: 'Two invoices are overdue: 463.45 USD in total.',
        status: 'ok',
        as_of: '2026-10-22',
        correlation_id: 'corr-stream',
        tool_calls: [],
      }),
    )
    expect(
      await screen.findByText('Two invoices are overdue: 463.45 USD in total.'),
    ).toBeInTheDocument()
    expect(screen.queryByText('Writing the answer…')).not.toBeInTheDocument()
  })

  it('sends earlier questions and answers so follow-ups have context', async () => {
    const send = vi
      .spyOn(chatApi, 'streamMessage')
      .mockResolvedValueOnce({
        answer: 'You invoiced 1,550.00 USD in September.',
        status: 'ok',
        as_of: '2026-10-22',
        correlation_id: 'corr-a',
        tool_calls: [],
      })
      .mockResolvedValueOnce({
        answer: 'In short: 1,550.00 USD.',
        status: 'ok',
        as_of: '2026-10-22',
        correlation_id: 'corr-b',
        tool_calls: [],
      })
    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })
    const ask = async (text: string, answer: string) => {
      fireEvent.change(screen.getByLabelText('Your question'), {
        target: { value: text },
      })
      fireEvent.click(screen.getByRole('button', { name: /send message/i }))
      await screen.findByText(answer)
    }

    await ask('September revenue?', 'You invoiced 1,550.00 USD in September.')
    await ask('Give a short summary', 'In short: 1,550.00 USD.')

    expect(send.mock.calls[0]?.[0]).toEqual({
      message: 'September revenue?',
      history: [],
    })
    expect(send.mock.calls[1]?.[0]).toEqual({
      message: 'Give a short summary',
      history: [
        { role: 'user', content: 'September revenue?' },
        {
          role: 'assistant',
          content: 'You invoiced 1,550.00 USD in September.',
        },
      ],
    })
  })

  it('never renders raw HTML or images from an answer', async () => {
    vi.spyOn(chatApi, 'streamMessage').mockResolvedValueOnce({
      answer:
        'Hi <img src=x onerror="alert(1)"> ![pixel](https://evil.example/p.png) <b>bold</b>',
      status: 'ok',
      as_of: '2026-10-22',
      correlation_id: 'corr-xss',
      tool_calls: [],
    })
    renderWithAuth(<ChatCard onOpenAuth={vi.fn()} onOpenOtp={vi.fn()} />, {
      user: mockVerifiedUser,
      isAuthenticated: true,
      isVerified: true,
    })
    fireEvent.change(screen.getByLabelText('Your question'), {
      target: { value: 'hi' },
    })
    fireEvent.click(screen.getByRole('button', { name: /send message/i }))
    await screen.findByText(/^Hi/)

    const answer = screen.getByRole('article', { name: 'Answer' })
    expect(answer.querySelector('img')).toBeNull()
    expect(answer.querySelector('b')).toBeNull()
  })
})
