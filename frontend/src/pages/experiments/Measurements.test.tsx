import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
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
      <SessionProvider>
        <MemoryRouter>{ui}</MemoryRouter>
      </SessionProvider>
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

// ——— The paper round trip: print, fill, upload ————————————————————————————————

const filledSeries = {
  measure: 'body_weight', label: 'Body weight', units: 'g', shape: 'longitudinal',
  blinded: false, auc_basis: null,
  groups: [{
    group: 1, label: 'Vehicle', code: '', is_control: true,
    points: [{ x: '2026-12-11', values: [24.3], n: 1, mean: 24.3, sd: null, sem: null }],
    animals: [{ assignment: 10, uid: 'SYN-01', x: '2026-12-11', value: 24.3 }],
  }],
}

const run = {
  id: 5, experiment: 1, kind: 'gtt', kind_label: 'Glucose tolerance (GTT)', label: '',
  title: 'GTT', performed_on: '2026-12-11', fast_hours: 6, challenge_dose: 2,
  challenge_units: 'g/kg', route: 'ip', readings: 24, notes: '',
}

/** Like mockFetch, but the study already holds readings and has run a session. */
function mockLoaded() {
  const calls: Call[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string,
                                      options: { method?: string; body?: string } = {}) => {
    const path = String(url)
    calls.push({ url: path, method: options.method ?? 'GET',
                 body: options.body ? JSON.parse(options.body) : {} })
    let payload: unknown = {}
    if (path.startsWith('/api/session/')) payload = session
    else if (path.includes('/measures/')) payload = catalogue
    else if (path.includes('/measured/')) {
      payload = { measured: [
        { measure: 'body_weight', label: 'Body weight', units: 'g', shape: 'longitudinal',
          sessions: [] },
        { measure: 'glucose', label: 'Blood glucose', units: 'mg/dL', shape: 'curve',
          sessions: [5] },
      ] }
    } else if (path.includes('/assay-sessions/')) {
      payload = { count: 1, next: null, previous: null, results: [run] }
    } else if (path.includes('/series/')) payload = filledSeries
    else if (path.includes('/measurements/')) payload = { recorded: 2, measurements: [] }
    return { ok: true, status: 200, text: async () => JSON.stringify(payload) } as Response
  }))
  return calls
}

describe('Uploading a filled sheet', () => {
  async function openUpload() {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))
    fireEvent.click(screen.getByRole('button', { name: /upload a filled sheet/i }))
    return screen.getByPlaceholderText(/animal,2026/i)
  }

  it('shows what it read before anything is saved', async () => {
    const paste = await openUpload()
    fireEvent.change(paste, {
      target: { value: 'animal,2026-12-11\nSYN-01,24.3\nSYN-02,25.1\n' } })

    // The preview names every value before anything is sent.
    const preview = screen.getByRole('button', { name: /save 2 readings/i })
    expect(preview).toBeInTheDocument()
    expect(screen.getByRole('row', { name: /SYN-01 24.3/ })).toBeInTheDocument()
  })

  it('refuses the whole file when a row cannot be placed', async () => {
    const paste = await openUpload()
    fireEvent.change(paste, {
      target: { value: 'animal,2026-12-11\nSYN-01,24.3\nSYN-99,25.1\n' } })

    expect(screen.getByRole('alert')).toHaveTextContent(/nothing has been saved/i)
    expect(screen.queryByRole('button', { name: /^save/i })).not.toBeInTheDocument()
  })

  it('sends the readings it showed, with their dates', async () => {
    const calls = mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))
    fireEvent.click(screen.getByRole('button', { name: /upload a filled sheet/i }))
    fireEvent.change(screen.getByPlaceholderText(/animal,2026/i), {
      target: { value: 'animal,2026-12-11\nSYN-01,24.3\nSYN-02,25.1\n' } })
    fireEvent.click(screen.getByRole('button', { name: /save 2 readings/i }))

    await waitFor(() => expect(written(calls)).toHaveLength(1))
    const rows = written(calls)[0].body.rows as { recorded_on: string; value: number }[]
    expect(rows).toHaveLength(2)
    expect(rows[0]).toMatchObject({ recorded_on: '2026-12-11', value: 24.3 })
  })

  it('offers a printable sheet whose columns match what it reads', async () => {
    mockFetch()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByLabelText('SYN-01'))
    const link = screen.getByRole('link', { name: /print a recording sheet/i })
    expect(link).toHaveAttribute('href', '/studies/1/record?measure=body_weight')
  })
})

describe('What a study has collected', () => {
  it('lists the sessions that were run, with their fast and challenge', async () => {
    mockLoaded()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => expect(screen.getByText(/sessions run on this study/i))
      .toBeInTheDocument())
    expect(screen.getByRole('row', { name: /glucose tolerance/i })).toHaveTextContent('6 h')
    expect(screen.getByRole('row', { name: /glucose tolerance/i })).toHaveTextContent('2 g/kg ip')
  })

  it('will not offer to remove a session that holds readings', async () => {
    mockLoaded()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByText(/sessions run on this study/i))
    expect(screen.queryByRole('button', { name: /^remove$/i })).not.toBeInTheDocument()
  })

  it('opens a measure to the animal-by-animal table, and not before', async () => {
    mockLoaded()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByText(/what has been collected/i))

    const head = screen.getByRole('button', { name: /body weight.*day by day/i })
    expect(head).toHaveAttribute('aria-expanded', 'false')

    fireEvent.click(head)
    await waitFor(() => expect(screen.getByRole('row', { name: /SYN-01 Vehicle 24.3/ }))
      .toBeInTheDocument())
  })

  it('separates a measure read inside a session from the same measure day by day', async () => {
    mockLoaded()
    show(<Measurements study={study} animals={animals} />)
    await waitFor(() => screen.getByText(/what has been collected/i))
    // The GTT glucose is its own row, dated, because two GTTs are two results.
    expect(screen.getByRole('button', { name: /blood glucose.*2026-12-11/i })).toBeInTheDocument()
  })
})
