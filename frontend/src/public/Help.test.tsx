import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Help from './Help'
import Contact from './Contact'

const site = {
  name: 'Colony', institution: '', contact_name: '', contact_email: '',
  it_help: 'helpdesk@example.invalid', ai_policy_url: '',
}

function mockFetch(payload: unknown = site) {
  const calls: { url: string; method: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: { method?: string; body?: string } = {}) => {
    calls.push({ url: String(url), method: options.method ?? 'GET',
                 body: options.body ? JSON.parse(options.body) : {} })
    return { ok: true, status: 200, text: async () => JSON.stringify(payload) } as Response
  }))
  return calls
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function show(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Help', () => {
  it('sends a report without needing an account or a name', async () => {
    const calls = mockFetch({ id: 1, detail: 'Thank you' })
    show(<Help />)

    fireEvent.change(screen.getByLabelText(/in one line/i), {
      target: { value: 'The Lines tab shows an error' },
    })
    fireEvent.click(screen.getByRole('button', { name: /send report/i }))

    await waitFor(() => expect(screen.getByText(/thank you/i)).toBeInTheDocument())
    const write = calls.find((call) => call.method === 'POST')
    expect(write?.url).toBe('/api/feedback/')
    expect(write?.body).toMatchObject({ summary: 'The Lines tab shows an error', reply_to: '' })
  })

  it('will not send an empty report', () => {
    const calls = mockFetch()
    show(<Help />)
    expect(screen.getByRole('button', { name: /send report/i })).toBeDisabled()
    expect(calls.some((call) => call.method === 'POST')).toBe(false)
  })
})

describe('Contact', () => {
  it('shows the configured administrator contact', async () => {
    mockFetch()
    show(<Contact />)
    await waitFor(() =>
      expect(screen.getByText('helpdesk@example.invalid')).toBeInTheDocument())
  })

  it('says a contact is unset rather than inventing one', async () => {
    mockFetch({ ...site, it_help: '', contact_email: '' })
    show(<Contact />)
    await waitFor(() =>
      expect(screen.getByText(/no contact has been set/i)).toBeInTheDocument())
    expect(screen.getByText(/no administrator contact has been configured/i)).toBeInTheDocument()
  })
})
