import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { SessionProvider } from '../../session'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CohortBuilder from './CohortBuilder'
import type { CohortPlan, Experiment } from '../../api'

const study = { id: 1, code: 'SYN-1', title: 'Test', groups: [], timepoints: [] } as unknown as Experiment

const plan: CohortPlan = {
  experiment: 'SYN-1',
  seed: 'seed-1',
  balance_by: ['sex'],
  groups: [
    { group: 1, name: 'Vehicle', label: 'Vehicle', already_assigned: 0, mean_weight_g: 22.1,
      mice: [{ mouse: 1, uid: 'SYN-01', sex: 'F', dob: null, age_days: 70, cage: null, litter: null,
               strain: null, genotypes: {}, weight_g: 22.1, eligible: true, problems: [] }] },
  ],
  not_used: [{ mouse: 9, uid: 'SYN-09', sex: 'M', dob: null, age_days: 70, cage: null, litter: null,
               strain: null, genotypes: {}, weight_g: null, eligible: false,
               problems: ['is an active breeder; take it out of its mating first'] }],
  warnings: ['groups are uneven: Vehicle n=1'],
}

const mouse = {
  key: 'mouse', name: 'Mouse', plural: 'mice', latin: 'Mus musculus', colour: '#2f6f4e',
  line_explorer: true, repositories: true, gene_source: 'MGI',
}

const session = {
  authenticated: true,
  username: 'demo',
  labs: [{ id: 7, name: 'Synthetic lab', role: 'member', species: 'mouse', species_info: mouse }],
}

function mockFetch() {
  const calls: { url: string; method: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: { method?: string; body?: string } = {}) => {
    const path = String(url)
    calls.push({
      url: path,
      method: options.method ?? 'GET',
      body: options.body ? JSON.parse(options.body) : {},
    })
    const payload = path.startsWith('/api/session/') ? session : plan
    return { ok: true, status: 200, text: async () => JSON.stringify(payload) } as Response
  }))
  return calls
}

/** The calls the component made, ignoring the session fetch the providers do. */
function studyCalls<T extends { url: string }>(calls: T[]): T[] {
  return calls.filter((call) => !call.url.startsWith('/api/session/'))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// The component reads the current lab from the session, as every page does, so the test has to
// render it inside the same providers the app uses.
function show(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  // Seed the session so the current lab is there on first render, as it is in the app by the
  // time a study page can be opened. Without this the test races the session request.
  client.setQueryData(['session'], session)
  return render(
    <QueryClientProvider client={client}>
      <SessionProvider>{ui}</SessionProvider>
    </QueryClientProvider>,
  )
}

describe('CohortBuilder', () => {
  it('proposing a split writes nothing until it is confirmed', async () => {
    const calls = mockFetch()
    show(<CohortBuilder study={study} onCommitted={() => {}} />)

    fireEvent.click(screen.getByRole('button', { name: /propose a split/i }))
    await waitFor(() => expect(screen.getByText(/nothing is assigned yet/i)).toBeInTheDocument())

    const sent = studyCalls(calls)
    expect(sent.map((c) => c.url)).toEqual(['/api/experiments/1/plan-cohort/'])
    expect(sent.some((c) => c.url.includes('commit-cohort'))).toBe(false)
  })

  it('confirming sends the plan that was shown', async () => {
    const calls = mockFetch()
    const onCommitted = vi.fn()
    show(<CohortBuilder study={study} onCommitted={onCommitted} />)

    fireEvent.click(screen.getByRole('button', { name: /propose a split/i }))
    await waitFor(() => screen.getByText(/nothing is assigned yet/i))
    fireEvent.click(screen.getByRole('button', { name: /assign these 1 animals/i }))

    await waitFor(() => expect(onCommitted).toHaveBeenCalled())
    const sent = studyCalls(calls)
    expect(sent[1].url).toBe('/api/experiments/1/commit-cohort/')
    expect(sent[1].method).toBe('POST')
  })

  it('shows warnings and why animals could not be used', async () => {
    mockFetch()
    show(<CohortBuilder study={study} onCommitted={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: /propose a split/i }))

    await waitFor(() => screen.getByText(/groups are uneven/i))
    expect(screen.getByText(/1 animal could not be used/i)).toBeInTheDocument()
  })

  it('names the lab in every write', async () => {
    // Without this the server answers "pass ?lab=<id> for a lab you belong to", because an
    // account can be in more than one lab and nothing may guess which one a study belongs to.
    const calls = mockFetch()
    show(<CohortBuilder study={study} onCommitted={() => {}} />)

    fireEvent.click(screen.getByRole('button', { name: /propose a split/i }))
    await waitFor(() => screen.getByText(/nothing is assigned yet/i))
    fireEvent.click(screen.getByRole('button', { name: /assign these 1 animals/i }))

    await waitFor(() => expect(studyCalls(calls)).toHaveLength(2))
    for (const call of studyCalls(calls)) {
      expect(call.body.lab).toBe(7)
    }
  })

  it('keeps the seed visible, because the split has to be reproducible', async () => {
    mockFetch()
    show(<CohortBuilder study={study} onCommitted={() => {}} />)
    const seed = screen.getByLabelText(/seed/i) as HTMLInputElement
    expect(seed.value).not.toBe('')
  })
})
