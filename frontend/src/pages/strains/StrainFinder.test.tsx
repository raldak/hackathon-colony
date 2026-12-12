import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { SessionProvider } from '../../session'
import { afterEach, describe, expect, it, vi } from 'vitest'
import StrainFinder from './StrainFinder'
import type { StrainSearch } from '../../api'

const mouse = {
  key: 'mouse', name: 'Mouse', plural: 'mice', latin: 'Mus musculus', colour: '#2f6f4e',
  line_explorer: true, repositories: true, gene_source: 'MGI',
}

const session = {
  authenticated: true,
  username: 'demo',
  labs: [{ id: 7, name: 'Synthetic lab', role: 'member', species: 'mouse', species_info: mouse }],
}

const result: StrainSearch = {
  query: 'Mfn2',
  gene_symbol: 'Mfn2',
  species: mouse,
  gene: null,
  not_covered: [],
  repositories: [
    { kind: 'mouse', kind_label: 'live mice or frozen embryos', allele_name: 'tm1a(SYN)Syn',
      allele_description: 'KO first allele', marker_symbol: 'Mfn2', mgi_id: 'MGI:0000001',
      repository: 'SYNREPO', order_url: 'https://example.invalid/order', production_centre: 'SYN',
      background: 'C57BL/6NTac', status: 'Genotype Confirmed', name: 'SYN-1' },
  ],
  stocks: [
    { repository: 'JAX', repository_name: 'The Jackson Laboratory', stock_id: '002784',
      full_id: 'JAX:002784', url: 'https://www.jax.org/strain/002784' },
  ],
  drivers: [],
  in_colony: {
    strains: [{ id: 1, name: 'B6.Syn-Mfn2/Syn', common_name: 'Synthetic floxed',
                background: 'C57BL/6J', source_id: '', mice: 4 }],
    loci: [],
  },
  elsewhere: [{ name: 'IMSR', what: 'every repository', url: 'https://example.invalid/imsr' }],
  problems: [],
}

function mockFetch(search: StrainSearch = result) {
  const calls: { url: string; method: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: { method?: string; body?: string } = {}) => {
    const path = String(url)
    calls.push({ url: path, method: options.method ?? 'GET',
                 body: options.body ? JSON.parse(options.body) : {} })
    let payload: unknown = search
    if (path.startsWith('/api/session/')) payload = session
    else if (path.startsWith('/api/wish-list/')) payload = { count: 0, next: null, previous: null, results: [] }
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

describe('StrainFinder', () => {
  it('searches in the current lab and shows what the colony already holds', async () => {
    const calls = mockFetch()
    show(<StrainFinder />)

    fireEvent.change(screen.getByLabelText(/gene, allele or line/i), { target: { value: 'Mfn2' } })
    fireEvent.click(screen.getByRole('button', { name: /^search$/i }))

    await waitFor(() => expect(screen.getByText('Synthetic floxed')).toBeInTheDocument())
    expect(screen.getByText('4 alive')).toBeInTheDocument()
    expect(screen.getByText('live mice or frozen embryos')).toBeInTheDocument()
    // The stock number is the orderable fact: a repository name alone is not actionable.
    expect(screen.getByText('JAX:002784')).toBeInTheDocument()

    const search = calls.find((call) => call.url.startsWith('/api/strain-finder/'))
    expect(search?.url).toContain('lab=7')
    expect(search?.url).toContain('q=Mfn2')
  })

  it('saving a line to the wish list sends the lab and the repository', async () => {
    const calls = mockFetch()
    show(<StrainFinder />)

    fireEvent.click(screen.getByRole('button', { name: 'Mfn2' }))
    await waitFor(() => expect(screen.getByText('tm1a(SYN)Syn')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: /add to wish list/i }))

    await waitFor(() => {
      const write = calls.find((call) => call.method === 'POST')
      expect(write?.url).toBe('/api/wish-list/')
      expect(write?.body).toMatchObject({ lab: 7, symbol: 'Mfn2', repository: 'SYNREPO' })
    })
  })

  it('says plainly that an empty IMPC result is not proof the line does not exist', async () => {
    mockFetch({ ...result, repositories: [], stocks: [], in_colony: { strains: [], loci: [] } })
    show(<StrainFinder />)

    fireEvent.change(screen.getByLabelText(/gene, allele or line/i), { target: { value: 'Mfn2' } })
    fireEvent.click(screen.getByRole('button', { name: /^search$/i }))

    await waitFor(() =>
      expect(screen.getByText(/only covers lines its own programmes made/i)).toBeInTheDocument())
    // The same honesty applies to the colony side: silence is not an answer.
    expect(screen.getByText(/not proof you don’t have it/i)).toBeInTheDocument()
    expect(screen.getByText(/not in that report/i)).toBeInTheDocument()
    // With nothing to order there is nothing to save, so no write button is offered.
    expect(screen.queryByRole('button', { name: /add to wish list/i })).not.toBeInTheDocument()
  })

})
