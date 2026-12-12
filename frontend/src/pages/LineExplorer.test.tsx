// Regression test for a bug the test suite could not see and a person found twice: a page that
// does not send the current lab. An account in more than one lab gets "pass ?lab=<id> for a lab
// you belong to" and the feature looks broken.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { SessionProvider } from '../session'
import { afterEach, describe, expect, it, vi } from 'vitest'
import LineExplorer from './LineExplorer'

const mouse = {
  key: 'mouse', name: 'Mouse', plural: 'mice', latin: 'Mus musculus', colour: '#2f6f4e',
  line_explorer: true, repositories: true, gene_source: 'MGI',
}

const session = {
  authenticated: true,
  username: 'demo',
  // Two labs: exactly the case that breaks a page which leaves the lab out.
  labs: [{ id: 7, name: 'Synthetic lab', role: 'member', species: 'mouse', species_info: mouse },
         { id: 8, name: 'Another synthetic lab', role: 'member', species: 'mouse', species_info: mouse }],
}

const answer = {
  question: 'Vil1-cre',
  answer: { line: 'Tg(Vil1-cre)997Gum', summary: 'A synthetic summary.', activity: [], caveats: [],
            gaps: [], key_papers: [] },
  flagged_citations: [],
  sources: { alleles: [], papers: [] },
  searches: [], model: 'synthetic', tokens: { input: 1, output: 1 }, seconds: 1, cached: false,
}

function mockFetch() {
  const calls: { url: string; method: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: { method?: string; body?: string } = {}) => {
    const path = String(url)
    calls.push({ url: path, method: options.method ?? 'GET',
                 body: options.body ? JSON.parse(options.body) : {} })
    const payload = path.startsWith('/api/session/') ? session : answer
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
  client.setQueryData(['session'], session)
  return render(
    <QueryClientProvider client={client}>
      <SessionProvider>{ui}</SessionProvider>
    </QueryClientProvider>,
  )
}

describe('LineExplorer', () => {
  it('sends the current lab with the question', async () => {
    const calls = mockFetch()
    show(<LineExplorer />)

    fireEvent.click(screen.getByRole('button', { name: 'Vil1-cre' }))

    await waitFor(() => {
      const ask = calls.find((call) => call.url === '/api/line-explorer/')
      expect(ask?.body).toMatchObject({ question: 'Vil1-cre', lab: 7 })
    })
  })

  it('names the lab it is asking in, so a two-lab account can see which', async () => {
    mockFetch()
    show(<LineExplorer />)
    await waitFor(() => expect(screen.getByText(/Synthetic lab/)).toBeInTheDocument())
  })
})
