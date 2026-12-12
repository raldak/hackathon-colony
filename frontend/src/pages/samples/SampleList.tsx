// Samples: what has been collected, what still needs putting away, and where everything is.
// Collecting happens on the study page, against a timepoint; this screen is about storage.

import { useCallback, useEffect, useState } from 'react'
import { api, ApiError, withParams, type Box, type Page, type StudySample } from '../../api'
import { useSession } from '../../session'
import StoreDialog from './StoreDialog'
import BoxGrid from './BoxGrid'
import FreezerSetup from './FreezerSetup'

type Tab = 'to-store' | 'stored' | 'finished' | 'freezers'

export default function SampleList() {
  const { lab } = useSession()
  const [tab, setTab] = useState<Tab>('to-store')
  const [samples, setSamples] = useState<StudySample[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [storing, setStoring] = useState<StudySample | null>(null)
  const [openBox, setOpenBox] = useState<Box | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    if (!lab) return
    try {
      const [samplePage, boxPage] = await Promise.all([
        api<Page<StudySample>>(withParams('/api/samples/', { lab: lab.id })),
        api<Page<Box>>(withParams('/api/boxes/', { lab: lab.id })),
      ])
      setSamples(samplePage.results)
      setBoxes(boxPage.results)
      setError('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load samples.')
    } finally {
      setLoading(false)
    }
  }, [lab])

  useEffect(() => {
    void load()
  }, [load])

  async function use(sample: StudySample, status: string) {
    const reason = window.prompt(`What happened to ${sample.uid}?`, 'ran the assay')
    if (reason === null) return
    try {
      await api(`/api/samples/${sample.id}/use/`,
                { method: 'POST', body: { lab: lab?.id, status, reason } })
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That did not work.')
    }
  }

  if (loading) return <p className="center muted">Loading…</p>

  const toStore = samples.filter((s) => s.status === 'stored' && s.box === null)
  const stored = samples.filter((s) => s.status === 'stored' && s.box !== null)
  const finished = samples.filter((s) => s.status !== 'stored')
  const shown = tab === 'to-store' ? toStore : tab === 'stored' ? stored : finished

  return (
    <section className="samples">
      <h1>Samples <span className="muted">{lab?.name}</span></h1>
      {error && <p className="error" role="alert">{error}</p>}

      <nav className="tabs" aria-label="Samples">
        <button type="button" className={tab === 'to-store' ? 'on' : ''}
                onClick={() => setTab('to-store')}>
          To put away {toStore.length > 0 && <span className="count">{toStore.length}</span>}
        </button>
        <button type="button" className={tab === 'stored' ? 'on' : ''}
                onClick={() => setTab('stored')}>In a box ({stored.length})</button>
        <button type="button" className={tab === 'finished' ? 'on' : ''}
                onClick={() => setTab('finished')}>Used up ({finished.length})</button>
        <button type="button" className={tab === 'freezers' ? 'on' : ''}
                onClick={() => setTab('freezers')}>Freezers and boxes</button>
      </nav>

      {tab === 'freezers' ? (
        <FreezerSetup boxes={boxes} onChanged={load} onOpenBox={setOpenBox} onError={setError} />
      ) : shown.length === 0 ? (
        <p className="muted">
          {tab === 'to-store'
            ? 'Nothing waiting. Samples appear here when they are collected on a study page.'
            : 'Nothing here yet.'}
        </p>
      ) : (
        <SampleTable samples={shown} tab={tab} onStore={setStoring} onUse={use} />
      )}

      {storing && (
        <StoreDialog sample={storing} boxes={boxes} onClose={() => setStoring(null)}
                     onStored={async () => { setStoring(null); await load() }}
                     onError={setError} />
      )}
      {openBox && <BoxGrid box={openBox} onClose={() => setOpenBox(null)} />}
    </section>
  )
}

function SampleTable({ samples, tab, onStore, onUse }: {
  samples: StudySample[]
  tab: Tab
  onStore: (sample: StudySample) => void
  onUse: (sample: StudySample, status: string) => void
}) {
  return (
    <table className="sample-table">
      <thead>
        <tr>
          <th>Sample</th><th>From</th><th>Tissue</th><th>Collected</th>
          <th>After dose</th><th>{tab === 'finished' ? 'Status' : 'Where'}</th><th />
        </tr>
      </thead>
      <tbody>
        {samples.map((sample) => (
          <tr key={sample.id}>
            <td>{sample.uid}</td>
            <td>{sample.mouse_uid}</td>
            <td>
              {sample.tissue}
              {sample.timepoint_label && <span className="muted small"> {sample.timepoint_label}</span>}
            </td>
            <td>{new Date(sample.collected_at).toLocaleString()}</td>
            <td>
              {sample.minutes_after_dose === null
                ? <span className="muted">—</span>
                : formatMinutes(sample.minutes_after_dose)}
            </td>
            <td>
              {tab === 'finished' ? sample.status.replace('_', ' ') : sample.location}
            </td>
            <td className="row-actions">
              {tab === 'to-store' && (
                <button type="button" onClick={() => onStore(sample)}>Put in a box</button>
              )}
              {tab === 'stored' && (
                <>
                  <button type="button" onClick={() => onStore(sample)}>Move</button>
                  <button type="button" className="quiet" onClick={() => onUse(sample, 'used_up')}>
                    Use up
                  </button>
                </>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// The real gap between dose and collection, not the planned one — that's what the analysis uses.
function formatMinutes(minutes: number): string {
  if (Math.abs(minutes) < 90) return `${Math.round(minutes)} min`
  const hours = minutes / 60
  return `${hours.toFixed(hours < 10 ? 1 : 0)} h`
}
