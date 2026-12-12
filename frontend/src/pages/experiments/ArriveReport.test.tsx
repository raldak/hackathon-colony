import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SessionProvider } from '../../session'
import ArriveReport from './ArriveReport'

const mouse = {
  key: 'mouse', name: 'Mouse', plural: 'mice', latin: 'Mus musculus', colour: '#2f6f4e',
  line_explorer: true, repositories: true, gene_source: 'MGI',
}
const session = {
  authenticated: true, username: 'demo',
  labs: [{ id: 7, name: 'Synthetic lab', role: 'member', species: 'mouse', species_info: mouse }],
}

const report = {
  study: { code: 'SYN-1', title: 'A synthetic study', aim: '', status: 'running',
           starts_on: '2026-12-01', ends_on: null, workspace: 'Synthetic lab' },
  generated_on: '2026-12-12',
  standard: 'ARRIVE 2.0 essential 10 (Percie du Sert et al., PLoS Biol 2020)',
  written_by: 'Assembled from records; no language model was involved',
  items: [
    { number: 1, title: 'Study design', text: 'Animals were allocated to 2 groups.',
      sentences: ['Animals were allocated to 2 groups.'],
      sources: ['study SYN-1', 'group Vehicle'], gaps: [] },
    { number: 4, title: 'Randomisation', text: '', sentences: [], sources: [],
      gaps: ['No randomisation is recorded for this study.'] },
  ],
  recommended: [
    { number: 0, title: 'Ethical statement', text: 'Under protocol SYN-001.',
      sentences: ['Under protocol SYN-001.'], sources: ['protocol SYN-001'], gaps: [] },
  ],
  gaps: ['No randomisation is recorded for this study.',
         'No sample-size justification is recorded.'],
}

function show() {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const payload = String(url).startsWith('/api/session/') ? session : report
    return { ok: true, status: 200, text: async () => JSON.stringify(payload) } as Response
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(['session'], session)
  return render(
    <QueryClientProvider client={client}>
      <SessionProvider>
        <MemoryRouter initialEntries={['/studies/1/arrive']}>
          <Routes><Route path="/studies/:id/arrive" element={<ArriveReport />} /></Routes>
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>)
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('The ARRIVE draft', () => {
  it('prints the sentences the records support', async () => {
    show()
    await waitFor(() =>
      expect(screen.getByText('Animals were allocated to 2 groups.')).toBeInTheDocument())
  })

  it('names the records each item was built from', async () => {
    show()
    await waitFor(() => screen.getByText(/Animals were allocated/))
    expect(screen.getByText(/study SYN-1, group Vehicle/)).toBeInTheDocument()
  })

  it('leaves an item it cannot answer visibly empty rather than filling it', async () => {
    show()
    await waitFor(() => screen.getByText('Randomisation'))
    expect(screen.getByText(/Nothing in the records answers this one/)).toBeInTheDocument()
  })

  it('puts every gap on screen, counted', async () => {
    show()
    await waitFor(() => screen.getByText(/Still to write \(2\)/))
    expect(screen.getByText('No sample-size justification is recorded.')).toBeInTheDocument()
  })

  it('says on the page that no model wrote it', async () => {
    show()
    // Twice on purpose: once in the controls, once in the printed header, because the printed
    // page leaves the screen and has to carry the claim with it.
    await waitFor(() => expect(screen.getAllByText(/no language model/i)).toHaveLength(2))
  })

  it('copies the draft, gaps and all, in one click', async () => {
    const writeText = vi.fn(async () => {})
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    show()
    await waitFor(() => screen.getByRole('button', { name: /copy the draft/i }))
    fireEvent.click(screen.getByRole('button', { name: /copy the draft/i }))

    await waitFor(() => expect(writeText).toHaveBeenCalled())
    const copied = writeText.mock.calls[0][0] as unknown as string
    expect(copied).toContain('1. Study design')
    expect(copied).toContain('Still to write:')
    // The gaps travel with the draft, so a pasted methods section cannot look finished.
    expect(copied).toContain('- No sample-size justification is recorded.')
  })
})
