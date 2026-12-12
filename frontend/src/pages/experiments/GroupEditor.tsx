// Groups and timepoints: the study's design. Edited here rather than in the Django admin, so a
// study can be set up and run from one screen.

import { useState, type FormEvent } from 'react'
import { api, ApiError, type Experiment, type Group, type Timepoint } from '../../api'
import { useSession } from '../../session'

const ROUTES = [
  ['none', 'No dosing'], ['po', 'Oral gavage (PO)'], ['ip', 'Intraperitoneal (IP)'],
  ['iv', 'Intravenous (IV)'], ['sc', 'Subcutaneous (SC)'], ['im', 'Intramuscular (IM)'],
  ['topical', 'Topical'], ['diet', 'In diet or water'],
]

export default function GroupEditor({ study, onChanged }: {
  study: Experiment
  onChanged: () => Promise<void> | void
}) {
  const { lab } = useSession()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function send(path: string, method: string, body?: Record<string, unknown>) {
    setBusy(true)
    setError('')
    try {
      await api(path, { method, body: body && { lab: lab?.id, ...body } })
      await onChanged()
      return true
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That did not work.')
      return false
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="design">
      {error && <p className="error" role="alert">{error}</p>}
      <GroupSection study={study} send={send} busy={busy} />
      <TimepointSection study={study} send={send} busy={busy} />
    </div>
  )
}

type Send = (path: string, method: string, body?: Record<string, unknown>) => Promise<boolean>

function GroupSection({ study, send, busy }: { study: Experiment; send: Send; busy: boolean }) {
  const [name, setName] = useState('')
  const [dose, setDose] = useState('')
  const [units, setUnits] = useState('mg/kg')
  const [route, setRoute] = useState('po')
  const [targetN, setTargetN] = useState('')
  const [isControl, setIsControl] = useState(false)

  async function add(event: FormEvent) {
    event.preventDefault()
    if (!name.trim()) return
    const ok = await send('/api/groups/', 'POST', {
      experiment: study.id,
      name: name.trim(),
      dose: dose === '' ? null : Number(dose),
      dose_units: units,
      route,
      target_n: targetN === '' ? 0 : Number(targetN),
      is_control: isControl,
      position: study.groups.length + 1,
    })
    if (ok) {
      setName('')
      setDose('')
      setTargetN('')
      setIsControl(false)
    }
  }

  return (
    <>
      <h3>Groups</h3>
      {study.groups.length === 0 && (
        <p className="muted">
          A study needs at least one group before animals can be split between them. A control and
          one or more doses is the usual shape.
        </p>
      )}

      <ul className="group-rows">
        {study.groups.map((group) => (
          <GroupRow key={group.id} group={group} send={send} busy={busy} />
        ))}
      </ul>

      <form onSubmit={add} className="add-row">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name, e.g. Vehicle"
               maxLength={80} aria-label="Group name" />
        <input type="number" step="any" min={0} value={dose} onChange={(e) => setDose(e.target.value)}
               placeholder="Dose" aria-label="Dose" className="narrow" />
        <input value={units} onChange={(e) => setUnits(e.target.value)} placeholder="units"
               maxLength={20} aria-label="Dose units" className="narrow" />
        <select value={route} onChange={(e) => setRoute(e.target.value)} aria-label="Route">
          {ROUTES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <input type="number" min={1} value={targetN} onChange={(e) => setTargetN(e.target.value)}
               placeholder="n" aria-label="Planned animals per group" className="narrow" />
        <label className="inline-check">
          <input type="checkbox" checked={isControl} onChange={(e) => setIsControl(e.target.checked)} />
          control
        </label>
        <button type="submit" disabled={busy || !name.trim()}>Add group</button>
      </form>
    </>
  )
}

function GroupRow({ group, send, busy }: { group: Group; send: Send; busy: boolean }) {
  const [editing, setEditing] = useState(false)
  const [dose, setDose] = useState(group.dose === null ? '' : String(group.dose))
  const [targetN, setTargetN] = useState(String(group.target_n || ''))

  async function save() {
    const ok = await send(`/api/groups/${group.id}/`, 'PATCH', {
      dose: dose === '' ? null : Number(dose),
      target_n: targetN === '' ? 0 : Number(targetN),
    })
    if (ok) setEditing(false)
  }

  function remove() {
    if (!window.confirm(`Remove the group "${group.name}"?`)) return
    void send(`/api/groups/${group.id}/`, 'DELETE')
  }

  return (
    <li>
      <span className="group-name">
        {group.name}
        {group.is_control && <span className="muted small"> control</span>}
        {group.code && <span className="muted small"> code {group.code}</span>}
      </span>

      {editing ? (
        <>
          <input type="number" step="any" min={0} value={dose} className="narrow"
                 onChange={(e) => setDose(e.target.value)} aria-label="Dose" />
          <span className="muted small">{group.dose_units}</span>
          <input type="number" min={0} value={targetN} className="narrow"
                 onChange={(e) => setTargetN(e.target.value)} aria-label="Planned n" />
          <button type="button" onClick={save} disabled={busy}>Save</button>
          <button type="button" className="quiet" onClick={() => setEditing(false)}>Cancel</button>
        </>
      ) : (
        <>
          <span className="muted">
            {group.dose === null ? 'no dose' : `${group.dose} ${group.dose_units}`}
            {group.route !== 'none' && ` · ${group.route}`}
            {' · '}{group.assigned} assigned
            {group.target_n > 0 && ` of ${group.target_n} planned`}
          </span>
          <button type="button" onClick={() => setEditing(true)} disabled={busy}>Edit</button>
          <button type="button" className="quiet" onClick={remove}
                  disabled={busy || group.assigned > 0}
                  title={group.assigned > 0
                    ? 'Animals are assigned to this group, so it cannot be removed'
                    : 'Remove this group'}>
            Remove
          </button>
        </>
      )}
    </li>
  )
}

function TimepointSection({ study, send, busy }: { study: Experiment; send: Send; busy: boolean }) {
  const [label, setLabel] = useState('')
  const [hours, setHours] = useState('')
  const [terminal, setTerminal] = useState(false)

  async function add(event: FormEvent) {
    event.preventDefault()
    if (!label.trim() || hours === '') return
    const ok = await send('/api/timepoints/', 'POST', {
      experiment: study.id,
      label: label.trim(),
      minutes_after_dose: Math.round(Number(hours) * 60),
      terminal,
    })
    if (ok) {
      setLabel('')
      setHours('')
      setTerminal(false)
    }
  }

  return (
    <>
      <h3>Timepoints</h3>
      <p className="muted small">
        Set as hours from the dose. The actual clock time comes from the dose each animal is given,
        so a late dose moves its own collections. Use a negative number for a pre-dose baseline.
      </p>

      <ul className="timepoint-rows">
        {study.timepoints.map((timepoint) => (
          <TimepointRow key={timepoint.id} timepoint={timepoint} send={send} busy={busy} />
        ))}
      </ul>

      <form onSubmit={add} className="add-row">
        <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Label, e.g. 4 h"
               maxLength={30} aria-label="Timepoint label" />
        <input type="number" step="any" value={hours} onChange={(e) => setHours(e.target.value)}
               placeholder="hours after dose" aria-label="Hours after dose" />
        <label className="inline-check">
          <input type="checkbox" checked={terminal} onChange={(e) => setTerminal(e.target.checked)} />
          terminal
        </label>
        <button type="submit" disabled={busy || !label.trim() || hours === ''}>Add timepoint</button>
      </form>
    </>
  )
}

function TimepointRow({ timepoint, send, busy }: {
  timepoint: Timepoint
  send: Send
  busy: boolean
}) {
  const hours = timepoint.minutes_after_dose / 60
  return (
    <li>
      <span className="group-name">{timepoint.label}</span>
      <span className="muted">
        {hours === 0 ? 'at dosing' : `${hours > 0 ? '+' : ''}${hours} h`}
        {timepoint.terminal && ' · terminal'}
      </span>
      <button type="button" className="quiet" disabled={busy}
              onClick={() => {
                if (window.confirm(`Remove the timepoint "${timepoint.label}"?`)) {
                  void send(`/api/timepoints/${timepoint.id}/`, 'DELETE')
                }
              }}>
        Remove
      </button>
    </li>
  )
}
