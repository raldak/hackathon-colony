import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { SessionProvider } from '../../session'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DraftGroups from './DraftGroups'
import type { DoseDraft } from '../../api'

const mouse = {
  key: 'mouse', name: 'Mouse', plural: 'mice', latin: 'Mus musculus', colour: '#2f6f4e',
  line_explorer: true, repositories: true, gene_source: 'MGI',
}

const session = {
  authenticated: true,
  username: 'demo',
  labs: [{ id: 7, name: 'Synthetic lab', role: 'member', species: 'mouse', species_info: mouse }],
}

const studies = {
  count: 1, next: null, previous: null,
  results: [{ id: 3, code: 'SYN-1', title: 'Synthetic study', groups: [], timepoints: [] }],
}

const draft: DoseDraft = {
  compound: 'metformin',
  route: 'oral gavage',
  route_code: 'po',
  groups: [
    { name: 'Vehicle', is_control: true, treatment: 'Vehicle', dose: null, dose_units: '',
      route: 'oral gavage', route_code: 'po', vehicle: 'water', schedule: '', citations: [] },
    { name: 'metformin 150 mg/kg', is_control: false, treatment: 'metformin', dose: 150,
      dose_units: 'mg/kg', route: 'oral gavage', route_code: 'po', vehicle: 'water',
      schedule: '150 mg/kg/day', citations: ['PMID:41063036'] },
  ],
  basis: [{ statement: '150 mg/kg/day', strain: 'C57BL/6J', purpose: 'MTD testing',
            tolerability: 'well tolerated', citations: ['PMID:41063036'] }],
  warnings: [],
  set_aside: [{ route: 'chow', doses: 1 }],
  confirm_before_use: ['Check every dose against your approved IACUC protocol.'],
}

function mockFetch() {
  const calls: { url: string; method: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: { method?: string; body?: string } = {}) => {
    const path = String(url)
    calls.push({ url: path, method: options.method ?? 'GET',
                 body: options.body ? JSON.parse(options.body) : {} })
    const payload = path.startsWith('/api/session/') ? session
      : path.startsWith('/api/experiments/') ? studies : { id: 1 }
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

describe('DraftGroups', () => {
  it('writes nothing until a study is chosen and the protocol check is ticked', async () => {
    const calls = mockFetch()
    show(<DraftGroups draft={draft} labId={7} />)
    await waitFor(() => expect(screen.getByText(/SYN-1/)).toBeInTheDocument())

    const save = screen.getByRole('button', { name: /save these groups/i })
    expect(save).toBeDisabled()

    fireEvent.change(screen.getByRole('combobox'), { target: { value: '3' } })
    expect(save).toBeDisabled()     // a study alone is not enough

    fireEvent.click(screen.getByRole('checkbox'))
    expect(save).toBeEnabled()

    expect(calls.some((call) => call.method === 'POST')).toBe(false)
  })

  it('saves the groups with the route code the study page understands', async () => {
    const calls = mockFetch()
    show(<DraftGroups draft={draft} labId={7} />)
    await waitFor(() => expect(screen.getByText(/SYN-1/)).toBeInTheDocument())

    fireEvent.change(screen.getByRole('combobox'), { target: { value: '3' } })
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: /save these groups/i }))

    await waitFor(() => expect(screen.getByText(/saved 2 groups/i)).toBeInTheDocument())
    const writes = calls.filter((call) => call.method === 'POST')
    expect(writes).toHaveLength(2)
    expect(writes[0].url).toBe('/api/groups/')
    expect(writes[0].body).toMatchObject({ experiment: 3, name: 'Vehicle', is_control: true, route: 'po' })
    expect(writes[1].body).toMatchObject({ dose: 150, dose_units: 'mg/kg', route: 'po' })
  })

  it('shows the route it used and the routes it set aside', async () => {
    mockFetch()
    show(<DraftGroups draft={draft} labId={7} />)
    expect(screen.getByText(/by oral gavage only/i)).toBeInTheDocument()
  })

  it('offers nothing to save when there is no honest draft', async () => {
    mockFetch()
    show(<DraftGroups draft={{ ...draft, groups: [], warnings: ['No cited mouse dose was found.'] }}
                      labId={7} />)
    expect(screen.getByText(/no cited mouse dose was found/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /save these groups/i })).not.toBeInTheDocument()
  })
})
