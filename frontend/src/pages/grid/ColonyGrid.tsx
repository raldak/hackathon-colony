// The colony as a sheet: animals, cages and matings in a grid that sorts, filters and edits the
// way the spreadsheet everyone arrived from does.
//
// This exists because the records were already in a spreadsheet before they were here, and the
// single biggest reason a colony database gets abandoned is that routine edits take more clicks
// than the sheet did. Doing twenty ear tags should be twenty double-clicks, not twenty page loads.
//
// What it deliberately keeps from the rest of the app: the rules. A cage change is a move, not an
// assignment, so the grid sends it to the move endpoint; the server's refusals ("this animal has
// genotypes that depend on its sex") appear in the cell rather than being swallowed. Everything
// the grid writes shows up in the animal's history exactly as if it had been typed on the detail
// page, because it is the same request.
//
// "Live" here means every fifteen seconds, and the row count says when it last looked. That is a
// deliberate choice over a websocket: the honest claim is that your colleague's change arrives
// within a few seconds, and a polling interval that anyone can read in this file is easier to
// trust than a socket that silently drops and leaves two people editing stale rows.

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import DataGrid, { type Column, type SaveResult } from './DataGrid'
import { api, ApiError, withParams, type Cage, type Mating, type Mouse, type Page } from '../../api'
import { useSession } from '../../session'

const REFRESH_MS = 15_000

const SEX = [
  { value: 'F', label: 'Female' },
  { value: 'M', label: 'Male' },
  { value: 'U', label: 'Unknown' },
]

type Tab = 'animals' | 'cages' | 'matings'

const TABS: { key: Tab; label: string; what: string }[] = [
  { key: 'animals', label: 'Animals', what: 'Every living animal in this workspace' },
  { key: 'cages', label: 'Cages', what: 'Cages, where they sit, and who is in them' },
  { key: 'matings', label: 'Matings', what: 'Pairs and trios, and what they have produced' },
]

/** Turn whatever the API refused into one line a person can act on.
 *
 * api() has already folded a field-keyed error body down to a sentence, so there is nothing to
 * unpack here — the job is only to make sure something readable reaches the cell rather than an
 * empty string or "[object Object]". */
export function refusal(error: unknown): string {
  if (error instanceof ApiError) return error.message || `The server refused it (${error.status}).`
  return error instanceof Error && error.message ? error.message : 'Could not save that.'
}

export default function ColonyGrid() {
  const { lab, canWrite } = useSession()
  const queryClient = useQueryClient()
  const [tab, setTab] = useState<Tab>('animals')

  const animals = useQuery({
    queryKey: ['grid', 'mice', lab?.id],
    queryFn: () => api<Page<Mouse>>(withParams('/api/mice/', { lab: lab?.id, status: 'alive', page_size: 500 })),
    enabled: !!lab && tab === 'animals',
    refetchInterval: REFRESH_MS,
  })
  const cages = useQuery({
    queryKey: ['grid', 'cages', lab?.id],
    queryFn: () => api<Page<Cage>>(withParams('/api/cages/', { lab: lab?.id, page_size: 500 })),
    enabled: !!lab && tab === 'cages',
    refetchInterval: REFRESH_MS,
  })
  const matings = useQuery({
    queryKey: ['grid', 'matings', lab?.id],
    queryFn: () => api<Page<Mating>>(withParams('/api/matings/', { lab: lab?.id, page_size: 500 })),
    enabled: !!lab && tab === 'matings',
    refetchInterval: REFRESH_MS,
  })

  const active = tab === 'animals' ? animals : tab === 'cages' ? cages : matings

  /** One cell, one request, through the same endpoint the detail page uses. */
  async function patch(path: string, field: string, value: string): Promise<SaveResult> {
    try {
      await api(path, { method: 'PATCH', body: { [field]: value === '' ? null : value } })
      await queryClient.invalidateQueries({ queryKey: ['grid'] })
      return { ok: true }
    } catch (error) {
      return { ok: false, message: refusal(error) }
    }
  }

  async function saveMouse(mouse: Mouse, field: string, value: string): Promise<SaveResult> {
    // A cage is not a field on an animal; it is a move, with a date and an event behind it.
    if (field === 'cage') {
      try {
        await api(`/api/mice/${mouse.id}/move/`, { method: 'POST', body: { cage: value } })
        await queryClient.invalidateQueries({ queryKey: ['grid'] })
        return { ok: true }
      } catch (error) {
        return { ok: false, message: refusal(error) }
      }
    }
    return patch(`/api/mice/${mouse.id}/`, field, value)
  }

  const mouseColumns: Column<Mouse>[] = [
    { key: 'uid', label: 'ID', value: (m) => m.uid, width: '9ch',
      render: (m) => <Link to={`/cages/${m.cage_barcode ?? ''}`}>{m.uid}</Link> },
    { key: 'ear_tag', label: 'Ear tag', value: (m) => m.ear_tag, edit: { field: 'ear_tag' }, width: '9ch' },
    { key: 'sex', label: 'Sex', value: (m) => m.sex, width: '7ch',
      edit: { field: 'sex', options: SEX, hint: 'Locked once genotypes or matings depend on it' } },
    { key: 'dob', label: 'Born', type: 'date', value: (m) => m.dob, width: '12ch',
      edit: { field: 'dob', hint: 'Owned by the litter for animals born here' } },
    { key: 'age', label: 'Age', type: 'number', value: (m) => m.age_days, width: '7ch',
      render: (m) => (m.age_days === null ? '' : `P${m.age_days}`) },
    { key: 'strain', label: 'Strain', value: (m) => m.strain_name },
    { key: 'generation', label: 'Gen', value: (m) => m.generation, edit: { field: 'generation' }, width: '7ch' },
    { key: 'cage', label: 'Cage', value: (m) => m.cage_barcode, width: '11ch',
      edit: { field: 'cage', hint: 'Type a cage barcode — this records a move' } },
    { key: 'genotype', label: 'Genotype', value: (m) => m.genotypes.map((g) => `${g.locus} ${g.value}`).join(', ') },
    { key: 'notes', label: 'Notes', value: (m) => m.notes, edit: { field: 'notes' } },
  ]

  const cageColumns: Column<Cage>[] = [
    { key: 'barcode', label: 'Cage', value: (c) => c.barcode, width: '12ch',
      render: (c) => <Link to={`/cages/${c.barcode}`}>{c.barcode}</Link> },
    { key: 'kind', label: 'Kind', value: (c) => c.kind, width: '10ch' },
    { key: 'status', label: 'Status', value: (c) => c.status, width: '9ch' },
    { key: 'position', label: 'Position', value: (c) => c.position, edit: { field: 'position' }, width: '10ch' },
    { key: 'n', label: 'Animals', type: 'number', value: (c) => c.occupants.length, width: '8ch' },
    { key: 'residents', label: 'Who is in it', value: (c) => c.residents.join(', ') },
    { key: 'protocol', label: 'Protocol', value: (c) => c.protocol_number, width: '12ch' },
    { key: 'opened_on', label: 'Opened', type: 'date', value: (c) => c.opened_on, width: '12ch' },
    { key: 'notes', label: 'Notes', value: (c) => c.notes, edit: { field: 'notes' } },
  ]

  const matingColumns: Column<Mating>[] = [
    { key: 'code', label: 'Mating', value: (m) => m.code, width: '11ch' },
    { key: 'cage', label: 'Cage', value: (m) => m.cage_barcode, width: '12ch',
      render: (m) => <Link to={`/cages/${m.cage_barcode}`}>{m.cage_barcode}</Link> },
    { key: 'kind', label: 'Kind', value: (m) => m.kind, width: '9ch' },
    { key: 'status', label: 'Status', value: (m) => m.status, width: '9ch' },
    { key: 'setup_date', label: 'Set up', type: 'date', value: (m) => m.setup_date, width: '12ch' },
    { key: 'sires', label: 'Sire', value: (m) => m.current_sires.join(', ') },
    { key: 'dams', label: 'Dams', value: (m) => m.dams.join(', ') },
    { key: 'purpose', label: 'Purpose', value: (m) => m.purpose, edit: { field: 'purpose' } },
  ]

  return (
    <div className="stack">
      <header className="page-head">
        <h1>Colony sheet</h1>
        <p className="muted">
          Sort by any column, filter in more than one at once, double-click a cell to change it.
          Edits go through the same checks as every other screen, and the figures refresh about
          every {REFRESH_MS / 1000} seconds so you see your colleagues' changes without reloading.
        </p>
      </header>

      <nav className="tab-row" role="tablist" aria-label="What to show">
        {TABS.map((item) => (
          <button key={item.key} type="button" role="tab" aria-selected={tab === item.key}
                  className={tab === item.key ? 'on' : ''} title={item.what}
                  onClick={() => setTab(item.key)}>
            {item.label}
          </button>
        ))}
      </nav>

      {active.isLoading && <p className="muted">Loading…</p>}
      {active.error && <p className="error" role="alert">{(active.error as Error).message}</p>}
      {!canWrite && (
        <p className="muted small">
          You have read access to this workspace, so the grid sorts and filters but does not edit.
        </p>
      )}

      {tab === 'animals' && animals.data && (
        <DataGrid<Mouse>
          rows={animals.data.results} columns={mouseColumns}
          rowKey={(m) => m.id} rowLabel={(m) => m.uid}
          canWrite={canWrite} busy={animals.isFetching} onSave={saveMouse}
        />
      )}
      {tab === 'cages' && cages.data && (
        <DataGrid<Cage>
          rows={cages.data.results} columns={cageColumns}
          rowKey={(c) => c.id} rowLabel={(c) => c.barcode}
          canWrite={canWrite} busy={cages.isFetching}
          onSave={(cage, field, value) => patch(`/api/cages/${cage.id}/`, field, value)}
        />
      )}
      {tab === 'matings' && matings.data && (
        <DataGrid<Mating>
          rows={matings.data.results} columns={matingColumns}
          rowKey={(m) => m.id} rowLabel={(m) => m.code}
          canWrite={canWrite} busy={matings.isFetching}
          onSave={(mating, field, value) => patch(`/api/matings/${mating.id}/`, field, value)}
        />
      )}
    </div>
  )
}
