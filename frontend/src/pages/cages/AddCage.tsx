// Open a new cage. Leaving the barcode blank lets the workspace number it, which is what you want
// when you are standing at the rack with a fresh card and no scanner.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, withParams, type Cage, type Page } from '../../api'
import { useSession } from '../../session'

type Protocol = { id: number; number: string; title: string; is_active: boolean }

const KINDS = [
  { value: 'holding', label: 'Holding', hint: 'Animals not breeding and not on a study' },
  { value: 'breeding', label: 'Breeding', hint: 'A pair, trio or harem' },
  { value: 'weaning', label: 'Weaning', hint: 'Pups just off the dam' },
  { value: 'experimental', label: 'Experimental', hint: 'Animals on a study' },
  { value: 'quarantine', label: 'Quarantine', hint: 'Incoming or isolated animals' },
]

export default function AddCage() {
  const { lab, canWrite } = useSession()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [barcode, setBarcode] = useState('')
  const [kind, setKind] = useState('holding')
  const [position, setPosition] = useState('')
  const [protocol, setProtocol] = useState('')
  const [notes, setNotes] = useState('')

  const protocols = useQuery({
    queryKey: ['protocols', lab?.id],
    queryFn: () => api<Page<Protocol>>(withParams('/api/protocols/', { lab: lab?.id })),
    enabled: !!lab,
  })

  const create = useMutation({
    mutationFn: () => api<Cage>('/api/cages/', {
      method: 'POST',
      body: {
        lab: lab?.id,
        kind,
        position: position.trim(),
        notes: notes.trim(),
        ...(barcode.trim() ? { barcode: barcode.trim() } : {}),
        ...(protocol ? { protocol: Number(protocol) } : {}),
      },
    }),
    onSuccess: (cage) => {
      queryClient.invalidateQueries({ queryKey: ['cages'] })
      navigate(`/cages/${encodeURIComponent(cage.barcode)}`)
    },
  })

  if (!canWrite) return <p className="card muted">You can read this workspace but not change it.</p>

  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }

  const live = (protocols.data?.results ?? []).filter((p) => p.is_active)

  return (
    <section className="stack narrow-page">
      <h1>Add a cage</h1>
      <form className="stack" onSubmit={submit}>
        <label>
          Cage card barcode
          <input value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off"
                 autoFocus placeholder="Scan the card, or leave blank to number it for you" />
        </label>

        <fieldset className="choice-group">
          <legend>What is this cage for</legend>
          {KINDS.map((choice) => (
            <label key={choice.value} className="choice">
              <input type="radio" name="kind" value={choice.value} checked={kind === choice.value}
                     onChange={() => setKind(choice.value)} />
              {choice.label} <span className="muted small">— {choice.hint}</span>
            </label>
          ))}
        </fieldset>

        <label>
          Position on the rack
          <input value={position} onChange={(e) => setPosition(e.target.value)} maxLength={8}
                 placeholder="e.g. C4" autoComplete="off" />
        </label>

        <label>
          Protocol
          <select value={protocol} onChange={(e) => setProtocol(e.target.value)}>
            <option value="">None yet</option>
            {live.map((p) => (
              <option key={p.id} value={p.id}>{p.number}{p.title && ` — ${p.title}`}</option>
            ))}
          </select>
        </label>
        <p className="muted small">
          Whether animals in this cage count toward a protocol's limit is a question for whoever
          holds the protocol. This only records which one you picked.
        </p>

        <label>
          Notes
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} />
        </label>

        {create.error && <p className="error" role="alert">{create.error.message}</p>}
        <div className="row">
          <button type="submit" disabled={create.isPending}>
            {create.isPending ? 'Opening…' : 'Open the cage'}
          </button>
          <button type="button" className="secondary" onClick={() => navigate('/cages')}>Cancel</button>
        </div>
      </form>
    </section>
  )
}
