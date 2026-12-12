// Collecting at a necropsy bench: tick the tissues, say how they are kept, done.
//
// This replaced a chain of window.prompt() calls. The prompts were fine for one tube of plasma and
// hopeless for a necropsy, where someone is holding forceps and taking twelve tissues from one
// animal. Ticking is also less error-prone than typing: "jejenum" and "jejunum" are two tissues to
// a database and one to a person.
//
// Sample IDs are generated, one per tissue, and shown before anything is written so they can be
// corrected. Nothing here writes directly; every tissue goes through /api/samples/collect/.

import { useEffect, useMemo, useState } from 'react'
import { api, ApiError, type TissueGroups } from '../../api'
import { useSession } from '../../session'

export type CollectTarget = {
  mouse: number
  mouseUid: string
  assignment?: number
  timepoint?: number
  timepointLabel?: string
}

const PRESERVATION = [
  { value: 'snap_frozen', label: 'Snap frozen' },
  { value: 'rnalater', label: 'RNAlater' },
  { value: 'fresh', label: 'Fresh' },
  { value: 'fixed', label: 'Fixed, for histology' },
] as const

const FIXATIVES = [
  { value: 'nbf', label: '10% neutral buffered formalin' },
  { value: 'pfa', label: '4% paraformaldehyde' },
  { value: 'bouin', label: "Bouin's" },
  { value: 'zinc', label: 'Zinc formalin' },
  { value: 'ethanol', label: '70% ethanol' },
  { value: 'other', label: 'Other' },
]

// A short, safe stub for a sample ID. Not a format anyone has to keep — it is editable.
function slug(tissue: string) {
  return tissue.replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '').toLowerCase()
}

export default function CollectDialog({ target, onDone, onCancel }: {
  target: CollectTarget
  onDone: () => Promise<void> | void
  onCancel: () => void
}) {
  const { lab } = useSession()
  const [catalogue, setCatalogue] = useState<TissueGroups | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [typed, setTyped] = useState('')
  const [preservation, setPreservation] = useState<string>('snap_frozen')
  const [histology, setHistology] = useState(false)
  const [fixative, setFixative] = useState('nbf')
  const [fixativeOther, setFixativeOther] = useState('')
  const [cassette, setCassette] = useState('')
  const [stains, setStains] = useState('H&E')
  const [prefix, setPrefix] = useState('')
  const [notes, setNotes] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<string[]>([])

  useEffect(() => {
    const suffix = target.timepointLabel ? `-${target.timepointLabel.replace(/\s+/g, '')}` : ''
    setPrefix(`${target.mouseUid}${suffix}`)
  }, [target.mouseUid, target.timepointLabel])

  useEffect(() => {
    let live = true
    api<TissueGroups>('/api/samples/tissues/')
      .then((body) => { if (live) setCatalogue(body) })
      .catch(() => { if (live) setCatalogue({ groups: [], used_here: [] }) })
    return () => { live = false }
  }, [])

  // Ticking a tissue that is normally fixed offers histology rather than imposing it: plenty of
  // labs snap-freeze brain, and the app is in no position to argue.
  const suggestsFixing = useMemo(() => {
    if (!catalogue) return false
    const fixy = new Set(
      catalogue.groups.flatMap((g) => g.tissues.filter((t) => t.usually_fixed).map((t) => t.name)))
    return picked.some((t) => fixy.has(t))
  }, [catalogue, picked])

  function toggle(tissue: string) {
    setPicked((current) => current.includes(tissue)
      ? current.filter((t) => t !== tissue)
      : [...current, tissue])
  }

  function addTyped() {
    const tissue = typed.trim().toLowerCase()
    if (!tissue) return
    if (!picked.includes(tissue)) setPicked((current) => [...current, tissue])
    setTyped('')
  }

  const toHistology = histology || preservation === 'fixed'

  async function submit() {
    if (picked.length === 0) {
      setError('Tick at least one tissue.')
      return
    }
    if (fixative === 'other' && toHistology && !fixativeOther.trim()) {
      setError('Name the fixative.')
      return
    }
    setBusy(true)
    setError('')
    const written: string[] = []
    try {
      for (const tissue of picked) {
        const uid = `${prefix}-${slug(tissue)}`
        const sample = await api<{ id: number }>('/api/samples/collect/', {
          method: 'POST',
          body: {
            lab: lab?.id,
            mouse: target.mouse,
            assignment: target.assignment,
            timepoint: target.timepoint,
            tissue,
            uid,
            preservation: toHistology ? 'fixed' : preservation,
            notes,
          },
        })
        written.push(uid)
        if (toHistology) {
          await api(`/api/samples/${sample.id}/histology/`, {
            method: 'POST',
            body: {
              lab: lab?.id,
              fixative,
              fixative_other: fixativeOther,
              cassette: cassette.trim() ? `${cassette.trim()}-${slug(tissue)}` : '',
              stains,
            },
          })
        }
      }
      setDone(written)
      await onDone()
    } catch (err) {
      // Say what did land. A half-written necropsy is worse to discover later than now.
      const detail = err instanceof ApiError ? err.message : 'That did not work.'
      setError(written.length
        ? `${detail} — ${written.length} of ${picked.length} were recorded: ${written.join(', ')}.`
        : detail)
      setDone(written)
    } finally {
      setBusy(false)
    }
  }

  if (done.length > 0 && !error) {
    return (
      <div className="collect-dialog">
        <p className="ok" role="status">
          Recorded {done.length} {done.length === 1 ? 'sample' : 'samples'} from {target.mouseUid}
          {toHistology && ', in fixative'}.
        </p>
        <ul className="uid-list">{done.map((uid) => <li key={uid}><code>{uid}</code></li>)}</ul>
        <button type="button" onClick={onCancel}>Close</button>
      </div>
    )
  }

  return (
    <div className="collect-dialog">
      <div className="panel-head">
        <h3>
          Collect from {target.mouseUid}
          {target.timepointLabel && <span className="muted"> · {target.timepointLabel}</span>}
        </h3>
        <button type="button" className="quiet" onClick={onCancel}>Cancel</button>
      </div>

      {error && <p className="error" role="alert">{error}</p>}

      {catalogue === null ? <p className="muted">Loading the tissue list…</p> : (
        <div className="tissue-picker">
          {catalogue.groups.map((group) => (
            <fieldset key={group.name}>
              <legend>{group.name}</legend>
              <div className="chips">
                {group.tissues.map((tissue) => (
                  <button key={tissue.name} type="button"
                          className={picked.includes(tissue.name) ? 'chip-pick on' : 'chip-pick'}
                          aria-pressed={picked.includes(tissue.name)}
                          onClick={() => toggle(tissue.name)}>
                    {tissue.name}
                  </button>
                ))}
              </div>
            </fieldset>
          ))}
          {catalogue.used_here.length > 0 && (
            <fieldset>
              <legend>Used in this workspace before</legend>
              <div className="chips">
                {catalogue.used_here.map((tissue) => (
                  <button key={tissue} type="button"
                          className={picked.includes(tissue) ? 'chip-pick on' : 'chip-pick'}
                          aria-pressed={picked.includes(tissue)}
                          onClick={() => toggle(tissue)}>
                    {tissue}
                  </button>
                ))}
              </div>
            </fieldset>
          )}
        </div>
      )}

      <div className="field-row">
        <label>
          Something else
          <input value={typed} onChange={(e) => setTyped(e.target.value)}
                 placeholder="e.g. popliteal lymph node"
                 onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addTyped() } }} />
        </label>
        <button type="button" className="inline" onClick={addTyped}>Add</button>
      </div>

      <p className="picked-line">
        <strong>{picked.length}</strong> picked
        {picked.length > 0 && <>: {picked.join(', ')}</>}
      </p>

      <div className="field-row">
        <label>
          Kept as
          <select value={preservation} onChange={(e) => setPreservation(e.target.value)}>
            {PRESERVATION.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select>
        </label>
        <label>
          Sample ID prefix
          <input value={prefix} onChange={(e) => setPrefix(e.target.value)} />
        </label>
      </div>

      <label className="check">
        <input type="checkbox" checked={toHistology} disabled={preservation === 'fixed'}
               onChange={(e) => setHistology(e.target.checked)} />
        Prep these for histology
      </label>
      {suggestsFixing && !toHistology && (
        <p className="muted small">
          Some of what you picked is usually fixed rather than frozen. Your call.
        </p>
      )}

      {toHistology && (
        <div className="histology-fields">
          <div className="field-row">
            <label>
              Fixative
              <select value={fixative} onChange={(e) => setFixative(e.target.value)}>
                {FIXATIVES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
              </select>
            </label>
            {fixative === 'other' && (
              <label>
                Which one
                <input value={fixativeOther} onChange={(e) => setFixativeOther(e.target.value)} />
              </label>
            )}
          </div>
          <div className="field-row">
            <label>
              Cassette label
              <input value={cassette} onChange={(e) => setCassette(e.target.value)}
                     placeholder="optional" />
            </label>
            <label>
              Stains wanted
              <input value={stains} onChange={(e) => setStains(e.target.value)}
                     placeholder="H&amp;E, Masson's trichrome" />
            </label>
          </div>
          <p className="muted small">
            The clock starts now. Time in fixative is recorded, not judged — how long is right
            depends on the stain and the antibody, and that call is yours.
          </p>
        </div>
      )}

      <label>
        Notes
        <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)}
                  placeholder="Anything that applies to all of these" />
      </label>

      <div className="actions">
        <button type="button" onClick={submit} disabled={busy || picked.length === 0}>
          {busy ? 'Recording…' : `Record ${picked.length || ''} ${picked.length === 1 ? 'sample' : 'samples'}`}
        </button>
      </div>
    </div>
  )
}
