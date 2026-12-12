import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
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

function mockFetch() {
  const calls: { url: string; method: string }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: { method?: string } = {}) => {
    calls.push({ url: String(url), method: options.method ?? 'GET' })
    return { ok: true, status: 200, text: async () => JSON.stringify(plan) } as Response
  }))
  return calls
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('CohortBuilder', () => {
  it('proposing a split writes nothing until it is confirmed', async () => {
    const calls = mockFetch()
    render(<CohortBuilder study={study} onCommitted={() => {}} />)

    fireEvent.click(screen.getByRole('button', { name: /propose a split/i }))
    await waitFor(() => expect(screen.getByText(/nothing is assigned yet/i)).toBeInTheDocument())

    expect(calls.map((c) => c.url)).toEqual(['/api/experiments/1/plan-cohort/'])
    expect(calls.some((c) => c.url.includes('commit-cohort'))).toBe(false)
  })

  it('confirming sends the plan that was shown', async () => {
    const calls = mockFetch()
    const onCommitted = vi.fn()
    render(<CohortBuilder study={study} onCommitted={onCommitted} />)

    fireEvent.click(screen.getByRole('button', { name: /propose a split/i }))
    await waitFor(() => screen.getByText(/nothing is assigned yet/i))
    fireEvent.click(screen.getByRole('button', { name: /assign these 1 animals/i }))

    await waitFor(() => expect(onCommitted).toHaveBeenCalled())
    expect(calls[1].url).toBe('/api/experiments/1/commit-cohort/')
    expect(calls[1].method).toBe('POST')
  })

  it('shows warnings and why animals could not be used', async () => {
    mockFetch()
    render(<CohortBuilder study={study} onCommitted={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: /propose a split/i }))

    await waitFor(() => screen.getByText(/groups are uneven/i))
    expect(screen.getByText(/1 animal could not be used/i)).toBeInTheDocument()
  })

  it('keeps the seed visible, because the split has to be reproducible', async () => {
    mockFetch()
    render(<CohortBuilder study={study} onCommitted={() => {}} />)
    const seed = screen.getByLabelText(/seed/i) as HTMLInputElement
    expect(seed.value).not.toBe('')
  })
})
