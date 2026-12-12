// Collecting from a whole cage at once, against a schema the lab agreed on beforehand.
//
// The bench problem this solves: a necropsy round is three animals by twelve tissues, and doing
// that one dialog at a time is thirty-six interactions while someone is holding forceps. Picking
// the cage and the schema makes it two.
//
// Two things it insists on. The tissue list is chosen before the animals are opened, not typed
// during — that is what stops one study ending up with "left kidney", "kidney (L)" and "kidneys".
// And the write is all or nothing: discovering afterwards that eight of twelve tubes were
// recorded is worse than discovering that none were, because now you have to work out which.
//
// What comes back is the list of sample IDs, every one carrying the animal it came from, with
// the labels one click away.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, withParams, type CollectionSchema, type Mouse, type Page, type StudySample } from '../../api'
import { useSession } from '../../session'

const PRESERVATION = [
  { value: 'snap_frozen', label: 'Snap frozen' },
  { value: 'rnalater', label: 'RNAlater' },
  { value: 'fresh', label: 'Fresh' },
  { value: 'fixed', label: 'Fixed, for histology' },
  { value: 'embedded', label: 'Paraffin or OCT' },
  { value: 'other', label: 'Other' },
]

type Item = { tissue: string; preservation: string; amount_units?: string }

export default function BatchCollect() {
  const { lab, canWrite } = useSession()
  const queryClient = useQueryClient()
  const navigate = useNavigate()

  const [cage, setCage] = useState('')
  const [chosen, setChosen] = useState<Set<number>>(new Set())
  const [schemaId, setSchemaId] = useState<number | ''>('')
  const [newSchema, setNewSchema] = useState<{ name: string; items: Item[] } | null>(null)
  const [notes, setNotes] = useState('')
  const [made, setMade] = useState<StudySample[] | null>(null)
  const [problem, setProblem] = useState('')

  const schemas = useQuery({
    queryKey: ['collection-schemas', lab?.id],
    queryFn: () => api<Page<CollectionSchema>>(withParams('/api/collection-schemas/', { lab: lab?.id })),
    enabled: !!lab,
  })

  const animals = useQuery({
    queryKey: ['batch-mice', lab?.id, cage],
    queryFn: () => api<Page<Mouse>>(withParams('/api/mice/', {
      lab: lab?.id, status: 'alive', ...(cage ? { cage } : {}), page_size: 200,
    })),
    enabled: !!lab && cage.trim() !== '',
  })

  const schema = schemas.data?.results.find((s) => s.id === schemaId)
  const rows = animals.data?.results ?? []
  const picked = rows.filter((mouse) => chosen.has(mouse.id))
  const tubes = picked.length * (schema?.items.length ?? 0)

  const collect = useMutation({
    mutationFn: () => api<StudySample[]>('/api/samples/collect-batch/', {
      method: 'POST',
      body: { mice: picked.map((mouse) => mouse.id), schema: schemaId, notes },
    }),
    onSuccess: async (samples) => {
      setMade(samples)
      setProblem('')
      setChosen(new Set())
      await queryClient.invalidateQueries({ queryKey: ['samples'] })
    },
    onError: (error) => setProblem(error instanceof ApiError ? error.message : String(error)),
  })

  const saveSchema = useMutation({
    mutationFn: (draft: { name: string; items: Item[] }) =>
      api<CollectionSchema>('/api/collection-schemas/', { method: 'POST', body: draft }),
    onSuccess: async (created) => {
      setNewSchema(null)
      setSchemaId(created.id)
      await queryClient.invalidateQueries({ queryKey: ['collection-schemas'] })
    },
    onError: (error) => setProblem(error instanceof ApiError ? error.message : String(error)),
  })

  if (!canWrite) {
    return <p className="muted">You have read access to this workspace, so you cannot record a collection.</p>
  }

  return (
    <div className="stack">
      <header className="page-head">
        <h1>Collect from a cage</h1>
        <p className="muted">
          Pick the animals, pick what you are taking, and every tube gets an ID that traces back
          to the animal it came from. Nothing is written until the whole round goes in.
        </p>
      </header>

      {problem && <p className="error" role="alert">{problem}</p>}

      <section className="panel">
        <div className="panel-head"><h2>1. Which animals</h2></div>
        <div className="panel-body stack">
          <label>
            Cage
            <input value={cage} onChange={(e) => { setCage(e.target.value); setChosen(new Set()) }}
                   placeholder="Cage barcode, e.g. C-00005" />
          </label>
          {animals.isLoading && <p className="muted">Looking…</p>}
          {cage.trim() !== '' && !animals.isLoading && rows.length === 0 && (
            <p className="empty">No living animal is in that cage.</p>
          )}
          {rows.length > 0 && (
            <>
              <button type="button" className="quiet"
                      onClick={() => setChosen(chosen.size === rows.length
                        ? new Set()
                        : new Set(rows.map((mouse) => mouse.id)))}>
                {chosen.size === rows.length ? 'Clear the cage' : `Take the whole cage (${rows.length})`}
              </button>
              <ul className="pick-list">
                {rows.map((mouse) => (
                  <li key={mouse.id}>
                    <label>
                      <input type="checkbox" checked={chosen.has(mouse.id)}
                             onChange={(e) => {
                               const next = new Set(chosen)
                               if (e.target.checked) next.add(mouse.id); else next.delete(mouse.id)
                               setChosen(next)
                             }} />
                      <b>{mouse.uid}</b>
                      <span className="muted small">
                        {mouse.sex} · {mouse.age_days === null ? 'age not recorded' : `P${mouse.age_days}`}
                        {mouse.strain_name ? ` · ${mouse.strain_name}` : ''}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head"><h2>2. What you are taking</h2></div>
        <div className="panel-body stack">
          <label>
            Collection schema
            <select value={schemaId} onChange={(e) => setSchemaId(e.target.value ? Number(e.target.value) : '')}>
              <option value="">Choose one…</option>
              {schemas.data?.results.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} — {item.tissue_count} tissue{item.tissue_count === 1 ? '' : 's'}
                </option>
              ))}
            </select>
          </label>
          {schema && (
            <ol className="schema-items">
              {schema.items.map((item, index) => (
                <li key={index}>
                  <b>{item.tissue}</b>
                  <span className="muted small">
                    {PRESERVATION.find((p) => p.value === item.preservation)?.label ?? item.preservation}
                  </span>
                </li>
              ))}
            </ol>
          )}
          {!newSchema ? (
            <button type="button" className="quiet"
                    onClick={() => setNewSchema({ name: '', items: [{ tissue: '', preservation: 'snap_frozen' }] })}>
              Write a new schema
            </button>
          ) : (
            <SchemaForm draft={newSchema} onChange={setNewSchema}
                        onCancel={() => setNewSchema(null)}
                        onSave={() => saveSchema.mutate(newSchema)}
                        saving={saveSchema.isPending} />
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head"><h2>3. Record it</h2></div>
        <div className="panel-body stack">
          <label>
            Notes on the round (optional)
            <input value={notes} onChange={(e) => setNotes(e.target.value)}
                   placeholder="e.g. fasted overnight, terminal bleed under isoflurane" />
          </label>
          <p className={tubes ? 'ok-note' : 'muted'}>
            {tubes
              ? `${picked.length} animal${picked.length === 1 ? '' : 's'} × ${schema!.items.length} tissue${schema!.items.length === 1 ? '' : 's'} = ${tubes} tube${tubes === 1 ? '' : 's'}.`
              : 'Pick at least one animal and a schema.'}
          </p>
          <div className="row">
            <button type="button" disabled={!tubes || collect.isPending}
                    onClick={() => collect.mutate()}>
              {collect.isPending ? 'Recording…' : `Record ${tubes || ''} sample${tubes === 1 ? '' : 's'}`}
            </button>
          </div>
        </div>
      </section>

      {made && (
        <section className="panel">
          <div className="panel-head">
            <h2>{made.length} sample{made.length === 1 ? '' : 's'} recorded</h2>
            <button type="button"
                    onClick={() => navigate(`/samples/labels?ids=${made.map((s) => s.id).join(',')}`)}>
              Print the tube labels
            </button>
          </div>
          <div className="panel-body">
            <table className="series-table">
              <thead><tr><th>Sample</th><th>Animal</th><th>Tissue</th><th>Kept as</th></tr></thead>
              <tbody>
                {made.map((sample) => (
                  <tr key={sample.id}>
                    <th scope="row">{sample.uid}</th>
                    <td>{sample.mouse_uid}</td>
                    <td>{sample.tissue}</td>
                    <td>{sample.preservation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted small">
              They are recorded but not stored anywhere yet — put them in a box from{' '}
              <Link to="/samples">Samples</Link>.
            </p>
          </div>
        </section>
      )}
    </div>
  )
}

function SchemaForm({ draft, onChange, onSave, onCancel, saving }: {
  draft: { name: string; items: Item[] }
  onChange: (draft: { name: string; items: Item[] }) => void
  onSave: () => void
  onCancel: () => void
  saving: boolean
}) {
  const ready = draft.name.trim() !== '' && draft.items.some((item) => item.tissue.trim() !== '')
  return (
    <div className="schema-form stack">
      <label>
        What to call it
        <input value={draft.name} onChange={(e) => onChange({ ...draft, name: e.target.value })}
               placeholder="e.g. Metabolic necropsy" />
      </label>
      <ol className="schema-rows">
        {draft.items.map((item, index) => (
          <li key={index}>
            <input value={item.tissue} aria-label={`Tissue ${index + 1}`} placeholder="Tissue"
                   onChange={(e) => {
                     const items = [...draft.items]
                     items[index] = { ...item, tissue: e.target.value }
                     onChange({ ...draft, items })
                   }} />
            <select value={item.preservation} aria-label={`How tissue ${index + 1} is kept`}
                    onChange={(e) => {
                      const items = [...draft.items]
                      items[index] = { ...item, preservation: e.target.value }
                      onChange({ ...draft, items })
                    }}>
              {PRESERVATION.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
            <button type="button" className="quiet" aria-label={`Remove tissue ${index + 1}`}
                    onClick={() => onChange({
                      ...draft, items: draft.items.filter((_, i) => i !== index),
                    })}>
              Remove
            </button>
          </li>
        ))}
      </ol>
      <div className="row">
        <button type="button" className="quiet"
                onClick={() => onChange({
                  ...draft, items: [...draft.items, { tissue: '', preservation: 'snap_frozen' }],
                })}>
          Add a tissue
        </button>
        <button type="button" disabled={!ready || saving} onClick={onSave}>
          {saving ? 'Saving…' : 'Save the schema'}
        </button>
        <button type="button" className="quiet" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}
