// Bringing a filled sheet back in: choose a file or paste the grid, see exactly what was read,
// then save it.
//
// The preview is the point. An upload that silently drops the rows it could not match is how a
// group quietly ends up with n=4 in a figure that says n=6, so nothing is saved until the screen
// has said which animal, which column and which value — and a row it cannot place stops the whole
// upload rather than being skipped.

import { useMemo, useRef, useState } from 'react'
import { api, ApiError, type Assignment, type Experiment } from '../../api'
import { blocking, matchReadings, parseGrid } from './readings-csv'
import { pretty } from './charts'
import type { Draft } from './charts'

type Props = {
  study: Experiment
  animals: Assignment[]
  labId: number
  measure: string
  measureLabel: string
  units: string
  shape: 'longitudinal' | 'curve' | 'endpoint'
  sessionId: number | null
  /** Columns the blank template should offer: dates or minutes. */
  template: (string | number)[]
  onSaved: (count: number) => void | Promise<void>
}

export default function UploadReadings(props: Props) {
  const { study, animals, labId, measure, measureLabel, units, shape, sessionId, template } = props
  const [text, setText] = useState('')
  const [fileName, setFileName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const picker = useRef<HTMLInputElement>(null)

  const result = useMemo(
    () => (text.trim() === '' ? null : matchReadings(parseGrid(text), { animals, shape })),
    [text, animals, shape])
  const stoppers = result ? blocking(result.problems) : []
  const notes = result ? result.problems.filter((p) => !stoppers.includes(p)) : []

  async function read(file: File) {
    setFileName(file.name)
    setError('')
    try {
      setText(await file.text())
    } catch {
      setError('That file could not be read. A .csv or .tsv saved from a spreadsheet works best.')
    }
  }

  async function save() {
    if (!result || result.readings.length === 0) return
    setBusy(true)
    setError('')
    try {
      const rows = result.readings.map((reading: Draft) => ({
        assignment: reading.assignment,
        measure,
        value: reading.value,
        ...(shape === 'curve' ? { minutes: Number(reading.x) } : {}),
        ...(shape === 'longitudinal' ? { recorded_on: String(reading.x) } : {}),
      }))
      const saved = await api<{ recorded: number }>(
        `/api/experiments/${study.id}/measurements/`,
        { method: 'POST', body: { lab: labId, session: sessionId, rows } })
      setText('')
      setFileName('')
      if (picker.current) picker.current.value = ''
      await props.onSaved(saved.recorded)
    } catch (err) {
      setError(err instanceof ApiError ? err.message
                                       : 'Nothing was saved. The whole file goes in or none of it does.')
    } finally {
      setBusy(false)
    }
  }

  function downloadTemplate() {
    const columns = shape === 'endpoint' ? ['value'] : template.map(String)
    const lines = [['animal', ...columns].join(',')]
    for (const animal of animals) lines.push([animal.mouse_uid, ...columns.map(() => '')].join(','))
    const blob = new Blob([`${lines.join('\n')}\n`], { type: 'text/csv' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = `${study.code}-${measure}${sessionId ? `-session${sessionId}` : ''}.csv`
    link.click()
    URL.revokeObjectURL(link.href)
  }

  return (
    <div className="upload-readings">
      <p className="muted small">
        {measureLabel}{units && ` (${units})`} — first column the animal, then one column per{' '}
        {shape === 'curve' ? 'timepoint in minutes'
         : shape === 'longitudinal' ? 'date, written 2026-12-11' : 'value'}. The printed sheet
        heads its columns the same way, and so does the blank file below.
      </p>

      <div className="actions">
        <input ref={picker} type="file" accept=".csv,.tsv,.txt,text/csv"
               aria-label="Choose a file of readings"
               onChange={(e) => { const file = e.target.files?.[0]; if (file) void read(file) }} />
        <button type="button" className="quiet" onClick={downloadTemplate}>
          Download the blank grid
        </button>
      </div>

      <label className="paste">
        <span className="muted small">…or paste the grid straight from a spreadsheet</span>
        <textarea rows={4} value={text} onChange={(e) => { setText(e.target.value)
                                                           setFileName('') }}
                  placeholder={shape === 'curve' ? 'animal,0,15,30,60,90,120'
                                                 : 'animal,2026-12-11,2026-12-12'} />
      </label>

      {fileName && <p className="muted small">Read from {fileName}.</p>}
      {error && <p className="error" role="alert">{error}</p>}

      {result && (
        <div className="upload-preview">
          <p>
            <strong>{result.readings.length}</strong>{' '}
            {result.readings.length === 1 ? 'reading' : 'readings'} read
            {result.blank > 0 && <span className="muted"> · {result.blank} boxes left blank</span>}
          </p>

          {stoppers.length > 0 && (
            <div className="upload-problems" role="alert">
              <p><strong>Nothing has been saved.</strong> Fix these and try again:</p>
              <ul>{stoppers.map((problem) => <li key={problem}>{problem}</li>)}</ul>
            </div>
          )}
          {notes.map((note) => <p key={note} className="muted small">{note}</p>)}

          {result.readings.length > 0 && stoppers.length === 0 && (
            <>
              <div className="scroll-x">
                <table className="series-table">
                  <thead>
                    <tr>
                      <th>Animal</th>
                      {result.columns.map((column) => (
                        <th key={column.header}>{column.header || 'value'}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {[...new Set(result.readings.map((r) => r.uid))].map((uid) => (
                      <tr key={uid}>
                        <th scope="row">{uid}</th>
                        {result.columns.map((column) => {
                          const found = result.readings.find(
                            (r) => r.uid === uid && String(r.x) === String(column.x))
                          return <td key={column.header}>{found ? pretty(found.value) : '—'}</td>
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="actions">
                <button type="button" onClick={save} disabled={busy}>
                  {busy ? 'Saving…' : `Save ${result.readings.length} readings`}
                </button>
                <button type="button" className="quiet" onClick={() => { setText(''); setFileName('') }}>
                  Discard this file
                </button>
              </div>
              <p className="muted small">
                A reading that repeats one already saved for the same animal and{' '}
                {shape === 'curve' ? 'timepoint' : 'day'} replaces it, and the replacement is kept
                on that animal’s timeline.
              </p>
            </>
          )}
        </div>
      )}
    </div>
  )
}
