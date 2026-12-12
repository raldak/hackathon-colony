// One animal on study: record a dose, see what's due from that dose, collect a sample, or drop it.

import { useState } from 'react'
import { api, ApiError, type Assignment, type Experiment, type ScheduleRow } from '../../api'
import { useSession } from '../../session'
import CollectDialog, { type CollectTarget } from '../samples/CollectDialog'

export default function AnimalRow({ assignment, study, onChanged, onError }: {
  assignment: Assignment
  study: Experiment
  onChanged: () => Promise<void> | void
  onError: (message: string) => void
}) {
  const { lab } = useSession()
  const [open, setOpen] = useState(false)
  const [schedule, setSchedule] = useState<ScheduleRow[]>([])
  const [busy, setBusy] = useState(false)
  const [collecting, setCollecting] = useState<CollectTarget | null>(null)
  const lastDose = assignment.doses[assignment.doses.length - 1]

  // The lab goes with every write; the server will not guess it.
  async function send(path: string, body: Record<string, unknown> = {}) {
    setBusy(true)
    try {
      await api(path, { method: 'POST', body: { lab: lab?.id, ...body } })
      await onChanged()
      if (open) await loadSchedule()
    } catch (err) {
      onError(err instanceof ApiError ? err.message : 'That did not work.')
    } finally {
      setBusy(false)
    }
  }

  async function loadSchedule() {
    try {
      const body = await api<{ schedule: ScheduleRow[] }>(
        `/api/assignments/${assignment.id}/schedule/`)
      setSchedule(body.schedule)
    } catch {
      setSchedule([])
    }
  }

  async function toggle() {
    const next = !open
    setOpen(next)
    if (next) await loadSchedule()
  }

  function doseNow() {
    const weight = window.prompt(`Body weight of ${assignment.mouse_uid} in grams (optional)`)
    if (weight === null) return
    const value = weight.trim() === '' ? null : Number(weight)
    if (value !== null && (Number.isNaN(value) || value <= 0)) {
      onError('Enter the weight as a number of grams, or leave it blank.')
      return
    }
    void send(`/api/assignments/${assignment.id}/dose/`, { body_weight_g: value })
  }

  function exclude() {
    const reason = window.prompt(
      `Why is ${assignment.mouse_uid} leaving the study?\n` +
      'This goes in the report, so say what actually happened.')
    if (reason === null) return
    if (!reason.trim()) {
      onError('An exclusion needs a reason.')
      return
    }
    void send(`/api/assignments/${assignment.id}/exclude/`, { reason: reason.trim() })
  }

  return (
    <>
      <tr>
        <td>
          {assignment.mouse_uid}
          {assignment.animal_label && <span className="muted small"> {assignment.animal_label}</span>}
        </td>
        <td>{assignment.group_label}</td>
        <td>{assignment.cage_barcode || <span className="muted">—</span>}</td>
        <td>
          {assignment.doses.length === 0 ? <span className="muted">none</span>
            : `${assignment.doses.length} · last ${new Date(lastDose.given_at).toLocaleString()}`}
        </td>
        <td className="row-actions">
          <button type="button" onClick={doseNow} disabled={busy || study.status === 'complete'}>
            Dose
          </button>
          <button type="button" onClick={toggle}>{open ? 'Hide' : 'Timepoints'}</button>
          <button type="button" className="quiet" onClick={exclude} disabled={busy}>Drop</button>
        </td>
      </tr>
      {open && (
        <tr className="detail">
          <td colSpan={5}>
            {collecting ? (
              <CollectDialog target={collecting}
                             onDone={async () => { await onChanged(); await loadSchedule() }}
                             onCancel={() => setCollecting(null)} />
            ) : (
              <Schedule rows={schedule} busy={busy}
                        onCollect={(row) => setCollecting({
                          mouse: assignment.mouse,
                          mouseUid: assignment.mouse_uid,
                          assignment: assignment.id,
                          timepoint: row.timepoint,
                          timepointLabel: row.label,
                        })} />
            )}
          </td>
        </tr>
      )}
    </>
  )
}

// Times here come from the dose actually given, so a late dose moves its own collections.
function Schedule({ rows, onCollect, busy }: {
  rows: ScheduleRow[]
  onCollect: (row: ScheduleRow) => void
  busy: boolean
}) {
  if (rows.length === 0) {
    return (
      <p className="muted">
        Nothing due yet — timepoints are counted from the dose, so record the dose first.
      </p>
    )
  }
  const now = Date.now()

  return (
    <table className="schedule">
      <tbody>
        {rows.map((row) => {
          const due = new Date(row.due_at)
          const overdue = !row.collected && due.getTime() < now
          return (
            <tr key={row.timepoint} className={row.collected ? 'done' : overdue ? 'overdue' : ''}>
              <td>{row.label}{row.terminal && <span className="muted small"> terminal</span>}</td>
              <td>{due.toLocaleString()}</td>
              <td>
                {row.collected ? <span className="muted">collected</span>
                  : <button type="button" onClick={() => onCollect(row)} disabled={busy}>Collect</button>}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
