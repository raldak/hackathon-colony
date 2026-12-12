// A grid that behaves the way a spreadsheet behaves: click a header to sort, type in the filter
// row to narrow, double-click a cell to edit it, Enter to commit, Escape to put it back.
//
// The important decision is what this is *not*. It is not a second way into the database. Every
// edit goes out as the same request the detail page would send, so every rule the API enforces
// still holds: a sex that genotypes depend on stays locked, a date of birth owned by a litter is
// refused, a cage change is a move rather than a field assignment. When the server says no, the
// reason appears in the cell and the old value comes back. A grid that bypassed those checks
// would be faster to build and would quietly corrupt a colony.
//
// Bulk edit is the same thing in a loop, not a blanket update. Each row is sent on its own, and
// the ones the server refuses are listed by name with the reason it gave. Fifty rows where three
// are illegal should write forty-seven and tell you about three — not fail all fifty, and
// certainly not force all fifty through.

import { useMemo, useState } from 'react'

export type ColumnType = 'text' | 'number' | 'date' | 'choice'

export type Column<Row> = {
  key: string
  label: string
  type?: ColumnType
  /** Reading a value for display, sorting and filtering. */
  value: (row: Row) => string | number | null | undefined
  /** Absent means the column is read-only, and the cell says so when double-clicked. */
  edit?: { field: string; options?: { value: string; label: string }[]; hint?: string }
  /** Rendered instead of the plain value — links, chips. Filtering still uses value(). */
  render?: (row: Row) => React.ReactNode
  width?: string
}

export type SaveResult = { ok: true } | { ok: false; message: string }

type Props<Row> = {
  rows: Row[]
  columns: Column<Row>[]
  rowKey: (row: Row) => string | number
  rowLabel: (row: Row) => string
  canWrite: boolean
  onSave: (row: Row, field: string, value: string) => Promise<SaveResult>
  busy?: boolean
}

type Sort = { key: string; direction: 'asc' | 'desc' } | null

function isBlank(value: string | number | null | undefined) {
  return value === null || value === undefined || value === ''
}

function compare(a: string | number | null | undefined, b: string | number | null | undefined) {
  if (typeof a === 'number' && typeof b === 'number') return a - b
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' })
}

export function applyFilters<Row>(rows: Row[], columns: Column<Row>[], filters: Record<string, string>) {
  const active = Object.entries(filters).filter(([, term]) => term.trim() !== '')
  if (!active.length) return rows
  return rows.filter((row) => active.every(([key, term]) => {
    const column = columns.find((c) => c.key === key)
    if (!column) return true
    const cell = column.value(row)
    const text = cell === null || cell === undefined ? '' : String(cell)
    const wanted = term.trim().toLowerCase()
    if (wanted === '(blank)') return text === ''
    return text.toLowerCase().includes(wanted)
  }))
}

export function applySort<Row>(rows: Row[], columns: Column<Row>[], sort: Sort) {
  if (!sort) return rows
  const column = columns.find((c) => c.key === sort.key)
  if (!column) return rows
  const sign = sort.direction === 'asc' ? 1 : -1
  // Sorting a copy keeps the caller's array — and React Query's cache — untouched.
  //
  // Blanks are held out of the reversal and always sort last. An empty cell is missing
  // information, not a small value: a column sorted descending should open with the biggest
  // number, not with every animal nobody has measured yet.
  return [...rows].sort((a, b) => {
    const left = column.value(a)
    const right = column.value(b)
    if (isBlank(left) && isBlank(right)) return 0
    if (isBlank(left)) return 1
    if (isBlank(right)) return -1
    return sign * compare(left, right)
  })
}

export default function DataGrid<Row>({
  rows, columns, rowKey, rowLabel, canWrite, onSave, busy,
}: Props<Row>) {
  const [sort, setSort] = useState<Sort>(null)
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [editing, setEditing] = useState<{ row: string | number; key: string } | null>(null)
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState<string | null>(null)
  const [problem, setProblem] = useState<{ row: string | number; key: string; message: string } | null>(null)
  const [selected, setSelected] = useState<Set<string | number>>(new Set())
  const [bulk, setBulk] = useState<{ key: string; value: string } | null>(null)
  const [bulkReport, setBulkReport] = useState<string[] | null>(null)

  const shown = useMemo(
    () => applySort(applyFilters(rows, columns, filters), columns, sort),
    [rows, columns, filters, sort],
  )

  const filtersOn = Object.values(filters).some((term) => term.trim() !== '')

  function cycleSort(key: string) {
    setSort((current) => {
      if (!current || current.key !== key) return { key, direction: 'asc' }
      if (current.direction === 'asc') return { key, direction: 'desc' }
      return null   // third click clears it, so the natural order is always reachable
    })
  }

  function startEdit(row: Row, column: Column<Row>) {
    if (!canWrite || !column.edit) return
    const current = column.value(row)
    setProblem(null)
    setDraft(current === null || current === undefined ? '' : String(current))
    setEditing({ row: rowKey(row), key: column.key })
  }

  async function commit(row: Row, column: Column<Row>) {
    const key = rowKey(row)
    setEditing(null)
    const was = column.value(row)
    const unchanged = draft === (was === null || was === undefined ? '' : String(was))
    if (unchanged || !column.edit) return
    setSaving(`${key}:${column.key}`)
    const result = await onSave(row, column.edit.field, draft)
    setSaving(null)
    if (!result.ok) setProblem({ row: key, key: column.key, message: result.message })
  }

  async function runBulk(column: Column<Row>) {
    if (!bulk || !column.edit) return
    const targets = shown.filter((row) => selected.has(rowKey(row)))
    const refused: string[] = []
    setSaving('bulk')
    for (const row of targets) {
      const result = await onSave(row, column.edit.field, bulk.value)
      if (!result.ok) refused.push(`${rowLabel(row)} — ${result.message}`)
    }
    setSaving(null)
    setBulk(null)
    setBulkReport(refused.length
      ? [`${targets.length - refused.length} of ${targets.length} updated. These were refused:`, ...refused]
      : [`All ${targets.length} updated.`])
  }

  const bulkColumn = bulk ? columns.find((c) => c.key === bulk.key) : null
  const editable = columns.filter((c) => c.edit)

  return (
    <div className="grid-wrap">
      <div className="grid-bar">
        <span className="muted small">
          {shown.length} of {rows.length} row{rows.length === 1 ? '' : 's'}
          {filtersOn && ' shown'}
          {busy && ' · refreshing'}
        </span>
        {filtersOn && (
          <button type="button" className="quiet" onClick={() => setFilters({})}>
            Clear filters
          </button>
        )}
        {sort && (
          <button type="button" className="quiet" onClick={() => setSort(null)}>
            Clear sort
          </button>
        )}
        {canWrite && selected.size > 0 && (
          <span className="bulk-bar">
            <b>{selected.size} selected</b>
            <select value={bulk?.key ?? ''}
                    onChange={(e) => setBulk(e.target.value ? { key: e.target.value, value: '' } : null)}>
              <option value="">Set a column…</option>
              {editable.map((column) => (
                <option key={column.key} value={column.key}>{column.label}</option>
              ))}
            </select>
            {bulkColumn?.edit?.options ? (
              <select value={bulk?.value ?? ''}
                      onChange={(e) => setBulk({ key: bulk!.key, value: e.target.value })}>
                <option value="">Choose…</option>
                {bulkColumn.edit.options.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
            ) : bulkColumn ? (
              <input value={bulk?.value ?? ''} aria-label={`New ${bulkColumn.label}`}
                     type={bulkColumn.type === 'date' ? 'date' : 'text'}
                     onChange={(e) => setBulk({ key: bulk!.key, value: e.target.value })} />
            ) : null}
            {bulkColumn && (
              <button type="button" disabled={saving === 'bulk'}
                      onClick={() => runBulk(bulkColumn)}>
                {saving === 'bulk' ? 'Applying…' : `Apply to ${selected.size}`}
              </button>
            )}
            <button type="button" className="quiet" onClick={() => { setSelected(new Set()); setBulk(null) }}>
              Deselect
            </button>
          </span>
        )}
      </div>

      {bulkReport && (
        <div className={bulkReport.length > 1 ? 'notice warn' : 'notice'} role="status">
          <button type="button" className="quiet close" onClick={() => setBulkReport(null)}>Dismiss</button>
          {bulkReport.map((line, index) => <p key={index}>{line}</p>)}
        </div>
      )}

      <div className="scroll-x">
        <table className="data-grid">
          <thead>
            <tr>
              {canWrite && (
                <th className="pick">
                  <input type="checkbox" aria-label="Select every row shown"
                         checked={shown.length > 0 && shown.every((row) => selected.has(rowKey(row)))}
                         onChange={(e) => setSelected(e.target.checked
                           ? new Set(shown.map(rowKey))
                           : new Set())} />
                </th>
              )}
              {columns.map((column) => {
                const on = sort?.key === column.key
                return (
                  <th key={column.key} style={column.width ? { width: column.width } : undefined}
                      aria-sort={on ? (sort!.direction === 'asc' ? 'ascending' : 'descending') : 'none'}>
                    <button type="button" className="col-sort" onClick={() => cycleSort(column.key)}>
                      {column.label}
                      <span aria-hidden="true" className={`caret ${on ? sort!.direction : ''}`}>
                        {on ? (sort!.direction === 'asc' ? '▲' : '▼') : '⇅'}
                      </span>
                    </button>
                  </th>
                )
              })}
            </tr>
            <tr className="filter-row">
              {canWrite && <th className="pick" />}
              {columns.map((column) => (
                <th key={column.key}>
                  <input value={filters[column.key] ?? ''} placeholder="Filter"
                         aria-label={`Filter by ${column.label}`}
                         onChange={(e) => setFilters({ ...filters, [column.key]: e.target.value })} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && (
              <tr>
                <td colSpan={columns.length + (canWrite ? 1 : 0)} className="empty">
                  {rows.length === 0 ? 'Nothing here yet.' : 'No row matches these filters.'}
                </td>
              </tr>
            )}
            {shown.map((row) => {
              const key = rowKey(row)
              return (
                <tr key={key} className={selected.has(key) ? 'picked' : undefined}>
                  {canWrite && (
                    <td className="pick">
                      <input type="checkbox" aria-label={`Select ${rowLabel(row)}`}
                             checked={selected.has(key)}
                             onChange={(e) => {
                               const next = new Set(selected)
                               if (e.target.checked) next.add(key); else next.delete(key)
                               setSelected(next)
                             }} />
                    </td>
                  )}
                  {columns.map((column) => {
                    const isEditing = editing?.row === key && editing.key === column.key
                    const isSaving = saving === `${key}:${column.key}`
                    const failed = problem?.row === key && problem.key === column.key
                    const display = column.value(row)
                    return (
                      <td key={column.key}
                          className={[
                            column.edit ? 'editable' : 'readonly',
                            isSaving ? 'saving' : '',
                            failed ? 'refused' : '',
                          ].filter(Boolean).join(' ')}
                          onDoubleClick={() => startEdit(row, column)}
                          title={column.edit
                            ? (column.edit.hint ?? 'Double-click to edit')
                            : 'Read-only here'}>
                        {isEditing && column.edit?.options ? (
                          <select autoFocus value={draft}
                                  aria-label={`${column.label} for ${rowLabel(row)}`}
                                  onChange={(e) => setDraft(e.target.value)}
                                  onBlur={() => commit(row, column)}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Escape') setEditing(null)
                                    if (e.key === 'Enter') commit(row, column)
                                  }}>
                            <option value="">—</option>
                            {column.edit.options.map((option) => (
                              <option key={option.value} value={option.value}>{option.label}</option>
                            ))}
                          </select>
                        ) : isEditing ? (
                          <input autoFocus value={draft}
                                 type={column.type === 'date' ? 'date' : column.type === 'number' ? 'number' : 'text'}
                                 aria-label={`${column.label} for ${rowLabel(row)}`}
                                 onChange={(e) => setDraft(e.target.value)}
                                 onBlur={() => commit(row, column)}
                                 onKeyDown={(e) => {
                                   if (e.key === 'Escape') setEditing(null)
                                   if (e.key === 'Enter') commit(row, column)
                                 }} />
                        ) : (
                          <>
                            {column.render ? column.render(row) : (display ?? '')}
                            {isSaving && <span className="cell-note"> saving…</span>}
                          </>
                        )}
                        {failed && <span className="cell-problem">{problem.message}</span>}
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
