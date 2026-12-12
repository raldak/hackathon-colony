// The grid's job is to feel like a spreadsheet without becoming a second write path. Most of
// these tests are about the second half: a refusal has to reach the cell, a read-only column has
// to stay read-only, and a bulk edit has to report which rows the server would not take.

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DataGrid, { applyFilters, applySort, type Column, type SaveResult } from './DataGrid'

type Row = { id: number; uid: string; tag: string; sex: string; age: number | null }

const ROWS: Row[] = [
  { id: 1, uid: 'SYN-01', tag: 'a1', sex: 'F', age: 90 },
  { id: 2, uid: 'SYN-02', tag: '', sex: 'M', age: 30 },
  { id: 3, uid: 'SYN-03', tag: 'c3', sex: 'F', age: null },
]

const COLUMNS: Column<Row>[] = [
  { key: 'uid', label: 'ID', value: (r) => r.uid },
  { key: 'tag', label: 'Ear tag', value: (r) => r.tag, edit: { field: 'ear_tag' } },
  {
    key: 'sex', label: 'Sex', value: (r) => r.sex,
    edit: { field: 'sex', options: [{ value: 'F', label: 'Female' }, { value: 'M', label: 'Male' }] },
  },
  { key: 'age', label: 'Age', type: 'number', value: (r) => r.age },
]

afterEach(cleanup)

type Saver = (row: Row, field: string, value: string) => Promise<SaveResult>

const accepts: Saver = async () => ({ ok: true })

function show(onSave: Saver = vi.fn(accepts), canWrite = true) {
  render(
    <DataGrid<Row>
      rows={ROWS} columns={COLUMNS} rowKey={(r) => r.id} rowLabel={(r) => r.uid}
      canWrite={canWrite} onSave={onSave}
    />,
  )
  return onSave
}

function cell(uid: string, label: string) {
  const row = screen.getByText(uid).closest('tr')!
  const index = COLUMNS.findIndex((c) => c.label === label)
  return within(row).getAllByRole('cell')[index + 1]   // +1 for the select column
}

describe('sorting and filtering, without touching the source rows', () => {
  it('sorts text', () => {
    const sorted = applySort(ROWS, COLUMNS, { key: 'uid', direction: 'desc' })
    expect(sorted.map((r) => r.uid)).toEqual(['SYN-03', 'SYN-02', 'SYN-01'])
  })

  it('sorts numbers as numbers, not as strings', () => {
    const rows = [{ ...ROWS[0], age: 9 }, { ...ROWS[1], age: 100 }]
    expect(applySort(rows, COLUMNS, { key: 'age', direction: 'asc' }).map((r) => r.age))
      .toEqual([9, 100])
  })

  it('puts blanks last whichever way the column is sorted', () => {
    const up = applySort(ROWS, COLUMNS, { key: 'age', direction: 'asc' })
    const down = applySort(ROWS, COLUMNS, { key: 'age', direction: 'desc' })
    expect(up[up.length - 1].age).toBeNull()
    expect(down[down.length - 1].age).toBeNull()
  })

  it('leaves the array it was given alone', () => {
    const before = [...ROWS]
    applySort(ROWS, COLUMNS, { key: 'uid', direction: 'desc' })
    expect(ROWS).toEqual(before)
  })

  it('filters on part of a value, ignoring case', () => {
    expect(applyFilters(ROWS, COLUMNS, { uid: 'syn-0' })).toHaveLength(3)
    expect(applyFilters(ROWS, COLUMNS, { uid: '02' })).toHaveLength(1)
  })

  it('combines filters from more than one column', () => {
    expect(applyFilters(ROWS, COLUMNS, { sex: 'F', tag: 'c' })).toHaveLength(1)
  })

  it('finds empty cells with (blank)', () => {
    const found = applyFilters(ROWS, COLUMNS, { tag: '(blank)' })
    expect(found.map((r) => r.uid)).toEqual(['SYN-02'])
  })

  it('ignores a filter that is only whitespace', () => {
    expect(applyFilters(ROWS, COLUMNS, { uid: '   ' })).toHaveLength(3)
  })
})

describe('the grid on screen', () => {
  it('cycles a column through ascending, descending and back to unsorted', () => {
    show()
    const header = screen.getByRole('button', { name: /^ID/ })
    const column = () => screen.getAllByRole('row').slice(2).map((row) => row.textContent?.slice(0, 6))
    fireEvent.click(header)
    expect(column()[0]).toBe('SYN-01')
    fireEvent.click(header)
    expect(column()[0]).toBe('SYN-03')
    fireEvent.click(header)
    expect(screen.queryByRole('button', { name: 'Clear sort' })).not.toBeInTheDocument()
  })

  it('says how many rows a filter is hiding', () => {
    show()
    fireEvent.change(screen.getByLabelText('Filter by ID'), { target: { value: '01' } })
    expect(screen.getByText(/1 of 3 rows shown/)).toBeInTheDocument()
  })

  it('says so plainly when a filter matches nothing', () => {
    show()
    fireEvent.change(screen.getByLabelText('Filter by ID'), { target: { value: 'nobody' } })
    expect(screen.getByText('No row matches these filters.')).toBeInTheDocument()
  })

  it('opens an editor on double-click and saves what was typed', async () => {
    const onSave = show()
    fireEvent.doubleClick(cell('SYN-01', 'Ear tag'))
    const input = screen.getByLabelText('Ear tag for SYN-01')
    fireEvent.change(input, { target: { value: 'z9' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(ROWS[0], 'ear_tag', 'z9'))
  })

  it('offers a list rather than free text where the column has one', () => {
    show()
    fireEvent.doubleClick(cell('SYN-01', 'Sex'))
    const picker = screen.getByLabelText('Sex for SYN-01')
    expect(picker.tagName).toBe('SELECT')
    expect(within(picker).getByRole('option', { name: 'Female' })).toBeInTheDocument()
  })

  it('puts the old value back on Escape and saves nothing', () => {
    const onSave = show()
    fireEvent.doubleClick(cell('SYN-01', 'Ear tag'))
    const input = screen.getByLabelText('Ear tag for SYN-01')
    fireEvent.change(input, { target: { value: 'oops' } })
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(onSave).not.toHaveBeenCalled()
    expect(cell('SYN-01', 'Ear tag').textContent).toContain('a1')
  })

  it('does not send a request when the value did not change', async () => {
    const onSave = show()
    fireEvent.doubleClick(cell('SYN-01', 'Ear tag'))
    const input = screen.getByLabelText('Ear tag for SYN-01')
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(onSave).not.toHaveBeenCalled())
  })

  it('will not open an editor on a read-only column', () => {
    show()
    fireEvent.doubleClick(cell('SYN-01', 'ID'))
    expect(screen.queryByLabelText('ID for SYN-01')).not.toBeInTheDocument()
  })

  it('edits nothing at all for someone with read access', () => {
    show(vi.fn(accepts), false)
    fireEvent.doubleClick(cell('SYN-01', 'Ear tag'))
    expect(screen.queryByLabelText('Ear tag for SYN-01')).not.toBeInTheDocument()
  })

  it('shows the server reason in the cell when a save is refused', async () => {
    const onSave = vi.fn(async () => ({
      ok: false as const,
      message: 'SYN-01 has genotypes that depend on its sex',
    }))
    show(onSave)
    fireEvent.doubleClick(cell('SYN-01', 'Ear tag'))
    const input = screen.getByLabelText('Ear tag for SYN-01')
    fireEvent.change(input, { target: { value: 'z9' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(await screen.findByText('SYN-01 has genotypes that depend on its sex')).toBeInTheDocument()
  })
})

describe('bulk edit', () => {
  function selectAll() {
    fireEvent.click(screen.getByLabelText('Select every row shown'))
  }

  it('applies the change one row at a time, not as one blanket update', async () => {
    const onSave = show()
    selectAll()
    fireEvent.change(screen.getByRole('combobox', { name: '' }) ?? screen.getAllByRole('combobox')[0],
                     { target: { value: 'tag' } })
    fireEvent.change(screen.getByLabelText('New Ear tag'), { target: { value: 'batch' } })
    fireEvent.click(screen.getByRole('button', { name: /Apply to 3/ }))
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(3))
  })

  it('names the rows the server refused and keeps the rest', async () => {
    const onSave = vi.fn(async (row: Row) => (
      row.uid === 'SYN-02'
        ? { ok: false as const, message: 'that one is in a mating' }
        : { ok: true as const }
    ))
    show(onSave)
    selectAll()
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'tag' } })
    fireEvent.change(screen.getByLabelText('New Ear tag'), { target: { value: 'batch' } })
    fireEvent.click(screen.getByRole('button', { name: /Apply to 3/ }))
    expect(await screen.findByText('2 of 3 updated. These were refused:')).toBeInTheDocument()
    expect(screen.getByText('SYN-02 — that one is in a mating')).toBeInTheDocument()
  })

  it('only touches the rows a filter left on screen', async () => {
    const onSave = show()
    fireEvent.change(screen.getByLabelText('Filter by ID'), { target: { value: '01' } })
    selectAll()
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'tag' } })
    fireEvent.change(screen.getByLabelText('New Ear tag'), { target: { value: 'batch' } })
    fireEvent.click(screen.getByRole('button', { name: /Apply to 1/ }))
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
  })

  it('offers no bulk bar to someone with read access', () => {
    show(vi.fn(accepts), false)
    expect(screen.queryByLabelText('Select every row shown')).not.toBeInTheDocument()
  })
})
