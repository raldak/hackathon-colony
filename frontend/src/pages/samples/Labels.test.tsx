// A label is only useful if the three things that identify the tube survive on it. These tests
// pin that down, and pin down that the page never prints a sample from another workspace just
// because an id was pasted into the URL.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Labels from './Labels'
import { SessionProvider } from '../../session'

const SAMPLES = [
  { id: 1, uid: 'SYN-01-liver', mouse_uid: 'SYN-01', tissue: 'liver', collected_at: '2026-12-11T09:30:00Z' },
  { id: 2, uid: 'SYN-01-epididymal-fat', mouse_uid: 'SYN-01', tissue: 'epididymal fat', collected_at: '2026-12-11T09:31:00Z' },
  { id: 9, uid: 'OTHER-01-liver', mouse_uid: 'OTHER-01', tissue: 'liver', collected_at: '2026-12-01T09:00:00Z' },
]

function mockFetch() {
  return vi.fn(async (url: string) => {
    const body = url.includes('/api/session/')
      ? { authenticated: true, username: 'tech', labs: [{ id: 1, name: 'Lab', role: 'member' }] }
      : { count: SAMPLES.length, results: SAMPLES }
    return new Response(JSON.stringify(body), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    })
  })
}

function show(query: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrap = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <SessionProvider>{children}</SessionProvider>
    </QueryClientProvider>
  )
  return render(
    <MemoryRouter initialEntries={[`/samples/labels${query}`]}>
      <Labels />
    </MemoryRouter>,
    { wrapper: wrap },
  )
}

beforeEach(() => { vi.stubGlobal('fetch', mockFetch()) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('tube labels', () => {
  it('says there is nothing to print when no ids were given', () => {
    show('')
    expect(screen.getByText(/Nothing to print/)).toBeInTheDocument()
  })

  it('carries the sample id, the animal and the tissue on every label', async () => {
    show('?ids=1')
    expect(await screen.findByText('SYN-01-liver')).toBeInTheDocument()
    expect(screen.getByText('SYN-01 · liver')).toBeInTheDocument()
  })

  it('puts the collection date on the label', async () => {
    show('?ids=1')
    expect(await screen.findByText('2026-12-11')).toBeInTheDocument()
  })

  it('prints only the samples that were asked for', async () => {
    show('?ids=1,2')
    await waitFor(() => expect(screen.getByText('SYN-01-liver')).toBeInTheDocument())
    expect(screen.getByText('SYN-01-epididymal-fat')).toBeInTheDocument()
    expect(screen.queryByText('OTHER-01-liver')).not.toBeInTheDocument()
  })

  it('counts the labels and the sheets they will take', async () => {
    show('?ids=1,2')
    expect(await screen.findByText(/2 labels on 1 sheet/)).toBeInTheDocument()
  })

  it('warns rather than printing blanks when no id matches', async () => {
    show('?ids=404')
    expect(await screen.findByText(/None of those samples is in this workspace/)).toBeInTheDocument()
  })
})
