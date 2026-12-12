import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SessionProvider } from '../../session'
import Measurements from './Measurements'
import type { Assignment, Experiment } from '../../api'

const study = { id: 1, code: 'SYN-1', title: 'Test', groups: [], timepoints: [] } as unknown as Experiment

const animals = [
  { id: 10, group: 1, group_label: 'Vehicle', mouse_uid: 'SYN-01' },
  { id: 11, group: 2, group_label: 'Treated', mouse_uid: 'SYN-02' },
] as unknown as Assignment[]

const mouse = {
  key: 'mouse', name: 'Mouse', plural: 'mice', latin: 'Mus musculus', colour: '#2f6f4e',
  line_explorer: true, repositories: true, gene_source: 'MGI',
}

const session = {
  authenticated: true,
  username: 'demo',
  labs: [{ id: 7, name: 'Synthetic lab', role: 'member', species: 'mouse', species_info: mouse }],
}

const catalogue = {
  groups: [
    { name: 'Body and intake',
      measures: [{ key: 'body_weight', label: 'Body weight', units: 'g',
                   shape: 'longitudinal', group: 'Body and intake' }] },
    { name: 'Glucose homeostasis',
      measures: [{ key: 'glucose', label: 'Blood glucose', units: 'mg/dL',
                   shape: 'curve', group: 'Glucose homeostasis' },
                 { key: 'alt', label: 'ALT', units: 'U/L',
                   shape: 'endpoint', group: 'Liver' }] },
  ],
  curve_minutes: [0, 15, 30, 60, 90, 120],
}

const emptySeries = {
  measure: 'body_weight', label: 'Body weight', units: 'g', shape: 'longitudinal',
  blinded: false, auc_basis: null, groups: [],
}

type Call = { url: string; method: string; body: Record<string, unknown> }

function mockFetch(over: Record<string, unknown> = {}) {
  const calls: Call[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string,
                                      options: { method?: string; body?: string } = {}) => {
    const path = String(url)
    calls.push({ url: path, method: options.method ?? 'GET',
                 body: options.body ? JSON.parse(options.body) : {} })
    let payload: unknown = {}
    if (path.startsWith('/api/session/')) payload = session
    else if (path.includes('/measures/')) payload = catalogue
    else if (path.includes('/measured/')) payload = { measured: [] }
    else if (path.includes('/assay-sessions/')) {
      payload = options.method === 'POST'
        ? { id: 5, experiment: 1, kind: 'gtt', kind_label: 'Glucose tolerance (GTT)', label: '',
            title: 'GTT', performed_on: '2026-12-11', fast_hours: 6, challenge_dose: 2,
            challenge_units: 'g/kg', route: 'ip', readings: 0, notes: '' }
        : { count: 0, next: null, previous: null, results: [] }
    } else if (path.includes('/series/')) payload = emptySeries
    else if (path.includes('/measurements/')) payload = { recorded: 2, measurements: [] }
    payload = { ...(payload as object), ...over }
    return { ok: true, status: 200, text: async () => JSON.stringify(payload) } as Response
  }))
  return calls
}

function show(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(['session'], session)
  return render(
    <QueryClientProvider client={client}>
      <SessionProvider>{ui}</SessionProvider>
    </QueryClientProvider>,
  )
}

const written = (calls: Call[]) =>
  calls.filter((c) => c.method === 'POST' && c.url.includes('/measurements/'))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('Measurements', () => {
  it('offers a row for every animal on the study', async () => {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => expect(screen.getByLabelText('SYN-01')).toBeInTheDocument())
    expect(screen.getByLabelText('SYN-02')).toBeInTheDocument()
  })

  it('records nothing until there is something to record', async () => {
    const calls = mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    const record = screen.getByRole('button', { name: /record nothing/i })
    expect(record).toBeDisabled()
    expect(written(calls)).toHaveLength(0)
  })

  it('counts what has been typed but not yet saved', async () => {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    fireEvent.change(screen.getByLabelText('SYN-01'), { target: { value: '24.3' } })
    // The chart says so on its face, so nobody mistakes a half-entered round for the result.
    expect(screen.getByText(/1 not yet recorded/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /record 1 reading/i })).toBeEnabled()
  })

  it('ignores an empty box and anything that is not a number', async () => {
    const calls = mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    fireEvent.change(screen.getByLabelText('SYN-01'), { target: { value: '24.3' } })
    fireEvent.change(screen.getByLabelText('SYN-02'), { target: { value: 'oops' } })
    fireEvent.click(screen.getByRole('button', { name: /record 1 reading/i }))

    await waitFor(() => expect(written(calls)).toHaveLength(1))
    const rows = written(calls)[0].body.rows as { assignment: number }[]
    expect(rows).toHaveLength(1)
    expect(rows[0].assignment).toBe(10)
  })

  it('sends the day with a longitudinal reading, and names the lab', async () => {
    const calls = mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    fireEvent.change(screen.getByLabelText('SYN-01'), { target: { value: '24.3' } })
    fireEvent.click(screen.getByRole('button', { name: /record 1 reading/i }))

    await waitFor(() => expect(written(calls)).toHaveLength(1))
    const sent = written(calls)[0]
    expect(sent.body.lab).toBe(7)
    const rows = sent.body.rows as { recorded_on: string; measure: string }[]
    expect(rows[0].measure).toBe('body_weight')
    expect(rows[0].recorded_on).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  })

  it('clears the boxes once the round is in', async () => {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    fireEvent.change(screen.getByLabelText('SYN-01'), { target: { value: '24.3' } })
    fireEvent.click(screen.getByRole('button', { name: /record 1 reading/i }))

    await waitFor(() =>
      expect((screen.getByLabelText('SYN-01') as HTMLInputElement).value).toBe(''))
    expect(screen.getByRole('status')).toHaveTextContent(/recorded/i)
  })

  it('an endpoint measure asks for one value per animal, not a timepoint grid', async () => {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    fireEvent.change(screen.getByLabelText(/^measure$/i), { target: { value: 'alt' } })
    await waitFor(() => expect(screen.getByText(/enter the endpoint readings/i))
      .toBeInTheDocument())
    expect(screen.queryByText('30 min')).not.toBeInTheDocument()
  })

  it('a session turns the grid into animals by timepoint', async () => {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    fireEvent.click(screen.getByRole('button', { name: /new gtt/i }))
    fireEvent.click(screen.getByRole('button', { name: /create session/i }))

    await waitFor(() => expect(screen.getByText('30 min')).toBeInTheDocument())
    expect(screen.getByLabelText(/SYN-01 at 30 minutes/i)).toBeInTheDocument()
  })

  it('a session reading carries its timepoint and its session', async () => {
    const calls = mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))

    fireEvent.click(screen.getByRole('button', { name: /new gtt/i }))
    fireEvent.click(screen.getByRole('button', { name: /create session/i }))
    await waitFor(() => screen.getByLabelText(/SYN-01 at 30 minutes/i))

    fireEvent.change(screen.getByLabelText(/SYN-01 at 30 minutes/i),
                     { target: { value: '220' } })
    fireEvent.click(screen.getByRole('button', { name: /record 1 reading/i }))

    await waitFor(() => expect(written(calls)).toHaveLength(1))
    const sent = written(calls)[0]
    expect(sent.body.session).toBe(5)
    const rows = sent.body.rows as { minutes: number; recorded_on?: string }[]
    expect(rows[0].minutes).toBe(30)
    // The session owns the date, so a row inside one must not carry a second one.
    expect(rows[0].recorded_on).toBeUndefined()
  })

  it('says so plainly when there is nothing to show yet', async () => {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() =>
      expect(screen.getByText(/no readings yet/i)).toBeInTheDocument())
  })
})
