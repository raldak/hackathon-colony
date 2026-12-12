// Photograph a cage card and have it read. Useful when you are at the rack and the record is on
// the card rather than in the app, which is how most colonies actually run.
//
// Applying it does two things only: opens the cage if it is new, and moves the animals you ticked
// into it. Sex, birth date and genotype read off the card are shown so you can check them against
// the record, and are never written from a photograph.

import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiError, upload, uploadForm, type CardAnimal, type CardProposal, type Reading } from '../../api'
import { useSession } from '../../session'
import { Applied } from './GenotypeReview'

export default function CageCard() {
  const { lab, canWrite } = useSession()
  const [reading, setReading] = useState<Reading | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [barcode, setBarcode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (!canWrite) return <p className="card muted">You can read this workspace but not change it.</p>
  if (reading) return <CardReview reading={reading} onDone={() => { setReading(null); setFile(null) }} />

  async function read() {
    if (!file) return
    setBusy(true)
    setError('')
    try {
      setReading(await upload<Reading>('/api/readings/cage-card/',
                                       uploadForm({ lab: lab?.id, cage_barcode: barcode.trim() }, file)))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That could not be read.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="stack narrow-page">
      <h1>Read a cage card</h1>
      <p className="muted">
        Take a photo of the card and this transcribes it, then lines it up against what is on file.
        Nothing moves until you have checked it.
      </p>
      <form className="stack card" onSubmit={(e) => { e.preventDefault(); void read() }}>
        <label>
          The card
          <input type="file" accept="image/*" capture="environment" required
                 onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <label>
          Cage number, if the card is hard to read
          <input value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off"
                 placeholder="Leave blank to read it off the card" />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="row">
          <button type="submit" disabled={busy || !file}>{busy ? 'Reading…' : 'Read the card'}</button>
        </div>
        <p className="muted small">
          A straight-on photo with the whole card in frame reads best. The photo is read and then
          dropped; it is not stored.
        </p>
      </form>
    </section>
  )
}

function CardReview({ reading, onDone }: { reading: Reading; onDone: () => void }) {
  const { lab } = useSession()
  const queryClient = useQueryClient()
  const proposal = reading.proposal as CardProposal
  const [barcode, setBarcode] = useState(proposal.cage_barcode)
  const [animals, setAnimals] = useState<CardAnimal[]>(proposal.animals)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<Reading['result'] | null>(null)

  const ticked = animals.filter((a) => a.include && a.mouse)
  const edit = (index: number, change: Partial<CardAnimal>) =>
    setAnimals(animals.map((a, i) => (i === index ? { ...a, ...change } : a)))

  async function apply() {
    setBusy(true)
    setError('')
    try {
      const response = await api<{ result: Reading['result'] }>(
        `/api/readings/${reading.id}/apply/?lab=${lab?.id}`,
        { method: 'POST', body: { cage_barcode: barcode.trim(), kind: proposal.kind,
                                  animals: ticked.map((a) => ({ mouse: a.mouse, id: a.id })) } })
      setDone(response.result)
      for (const key of ['cage', 'cages', 'mice', 'tasks']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That could not be applied.')
    } finally {
      setBusy(false)
    }
  }

  if (done) return <Applied result={done} onDone={onDone} />

  return (
    <section className="stack">
      <h1>What the card says</h1>

      <div className="card stack">
        <label>
          Cage
          <input value={barcode} onChange={(e) => setBarcode(e.target.value)} autoComplete="off" />
        </label>
        <dl className="read-off">
          {proposal.protocol && <><dt>Protocol</dt><dd>{proposal.protocol}</dd></>}
          {proposal.principal_investigator && <><dt>PI</dt><dd>{proposal.principal_investigator}</dd></>}
          {proposal.line && <><dt>Line</dt><dd>{proposal.line}</dd></>}
          {proposal.kind && <><dt>Cage is for</dt><dd>{proposal.kind}</dd></>}
          {proposal.date_of_birth && <><dt>Date of birth</dt><dd>{proposal.date_of_birth}</dd></>}
          {proposal.other_text && <><dt>Also written</dt><dd>{proposal.other_text}</dd></>}
        </dl>
        <p className="muted small">
          These are read off the card for checking. Applying this records where the animals are,
          nothing else.
        </p>
      </div>

      {proposal.notes.map((note) => <p key={note} className="warn-list">{note}</p>)}
      {proposal.unreadable.length > 0 && (
        <ul className="warn-list">{proposal.unreadable.map((u) => <li key={u}>{u}</li>)}</ul>
      )}

      <h2>Animals on the card</h2>
      {animals.length === 0 && <p className="card muted">No animals could be read off this card.</p>}
      <ul className="plain stack">
        {animals.map((animal, index) => (
          <li key={`${animal.id}-${index}`} className={`card ${animal.problems.length ? 'has-problem' : ''}`}>
            <label className="check">
              <input type="checkbox" checked={animal.include} disabled={!animal.mouse}
                     onChange={(e) => edit(index, { include: e.target.checked })} />
              <span>
                <strong>{animal.mouse_uid ?? animal.id}</strong>
                {animal.sex && <span className={`sex sex-${animal.sex}`}>{animal.sex}</span>}
                {animal.current_cage && (
                  <span className="muted small"> · on file in {animal.current_cage}</span>
                )}
              </span>
            </label>
            <p className="muted small">read from “{animal.read_from}” · {animal.confidence} confidence</p>
            {(animal.genotype || animal.date_of_birth || animal.notes) && (
              <p className="muted small">
                Card also says: {[animal.genotype, animal.date_of_birth, animal.notes]
                  .filter(Boolean).join(' · ')} — not recorded from here.
              </p>
            )}
            {animal.problems.map((p) => <p key={p} className="warn small">{p}</p>)}
          </li>
        ))}
      </ul>

      {error && <p className="error" role="alert">{error}</p>}
      <div className="row sticky-actions">
        <button type="button" onClick={apply} disabled={busy || !barcode.trim()}>
          {busy ? 'Applying…' : `Put ${ticked.length} animal${ticked.length === 1 ? '' : 's'} in ${barcode || 'this cage'}`}
        </button>
        <button type="button" className="secondary" onClick={onDone}>Leave it for now</button>
      </div>
    </section>
  )
}
