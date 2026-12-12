// Turning a filled-in sheet back into readings.
//
// The grid this reads is the grid the printed sheet prints: first column the animal, one column
// per timepoint or date, with the headers written out so a transcribed sheet and an exported
// spreadsheet are the same file. Nothing is guessed. A row whose animal is not on the study, a
// cell that is not a number, a column header nobody can read — each is reported by name and the
// upload stops, because a silently skipped row is a hole in a figure that nobody ever finds.

import type { Assignment } from '../../api'
import type { Draft } from './charts'

export type Grid = { header: string[]; rows: string[][] }

/** Split one line of CSV or TSV, respecting quotes the way a spreadsheet writes them. */
function splitLine(line: string, separator: string): string[] {
  const out: string[] = []
  let field = ''
  let quoted = false
  for (let i = 0; i < line.length; i += 1) {
    const char = line[i]
    if (quoted) {
      if (char === '"' && line[i + 1] === '"') { field += '"'; i += 1 }
      else if (char === '"') quoted = false
      else field += char
    } else if (char === '"') quoted = true
    else if (char === separator) { out.push(field); field = '' }
    else field += char
  }
  out.push(field)
  return out.map((value) => value.trim())
}

export function parseGrid(text: string): Grid {
  const lines = text.split(/\r?\n/).filter((line) => line.trim() !== '')
  if (lines.length < 2) return { header: [], rows: [] }
  // Tabs win when they are there: pasting from a spreadsheet gives tabs, and a lab name with a
  // comma in it would otherwise split a column in two.
  const separator = lines[0].includes('\t') ? '\t' : ','
  const [header, ...rest] = lines.map((line) => splitLine(line, separator))
  return { header, rows: rest.filter((cells) => cells.some((cell) => cell !== '')) }
}

/** Columns the printed sheet carries for the person holding it, not for the data. */
const ASIDE = /^(#|no\.?|n|group|cage|sex|dob|notes?|observations?|comments?|init\.?|initials)$/i
const NAMES = /^(animal|animal id|animal_id|mouse|mouse id|uid|id|ear ?tag)$/i

export type Column = { header: string; x: string | number | null; ok: boolean }

export type MatchResult = {
  readings: Draft[]
  columns: Column[]
  problems: string[]
  /** How many cells were left blank — expected on a sheet, and worth showing. */
  blank: number
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

/** What a column header means, given what shape of measure is being uploaded. */
function readHeader(header: string, shape: 'longitudinal' | 'curve' | 'endpoint'): Column {
  const text = header.trim()
  if (shape === 'curve') {
    const minutes = Number(text.replace(/\s*min(ute)?s?$/i, '').trim())
    return { header, x: minutes, ok: Number.isFinite(minutes) }
  }
  if (shape === 'longitudinal') {
    const date = text.split(/\s+/)[0]
    return { header, x: date, ok: ISO_DATE.test(date) }
  }
  return { header, x: null, ok: true }
}

export function matchReadings(
  grid: Grid,
  { animals, shape }: { animals: Assignment[]; shape: 'longitudinal' | 'curve' | 'endpoint' },
): MatchResult {
  const problems: string[] = []
  const readings: Draft[] = []
  let blank = 0

  if (grid.rows.length === 0) {
    return { readings, columns: [], problems: ['Nothing to read: no rows under the headings.'],
             blank }
  }

  // Which column holds the animal, and which columns are the printed sheet's own furniture.
  // Somebody typing up a filled sheet keeps its # , Group, Cage and Notes columns, and that has
  // to work: the alternative is a parser that reads "#" as an animal and refuses the lot.
  const named = grid.header.findIndex((head) => NAMES.test(head.trim()))
  const animalAt = named === -1 ? (ASIDE.test(grid.header[0]?.trim() ?? '') ? 1 : 0) : named

  const columns: Column[] = []
  const at: number[] = []
  grid.header.forEach((head, index) => {
    if (index === animalAt || ASIDE.test(head.trim())) return
    columns.push(readHeader(head, shape))
    at.push(index)
  })

  for (const column of columns) {
    if (column.ok) continue
    problems.push(shape === 'curve'
      ? `“${column.header}” is not a number of minutes. A GTT column should read 0, 15, 30 …`
      : `“${column.header}” is not a date. Dates go in as 2026-12-11, the way the sheet prints them.`)
  }
  if (columns.length === 0) {
    problems.push('No value columns: after the animal there has to be at least one column of readings.')
  }
  if (shape === 'endpoint' && columns.length > 1) {
    problems.push('An endpoint measure takes one value per animal, so the sheet has one column.')
  }

  const byUid = new Map(animals.map((a) => [a.mouse_uid.trim().toLowerCase(), a]))
  const seen = new Set<string>()

  for (const row of grid.rows) {
    const name = (row[animalAt] ?? '').trim()
    const key = name.toLowerCase()
    if (key === '') continue
    const animal = byUid.get(key)
    if (!animal) {
      problems.push(`${name} is not an animal on this study.`)
      continue
    }
    if (seen.has(key)) {
      problems.push(`${name} appears on more than one row. Which reading is the right one?`)
      continue
    }
    seen.add(key)

    columns.forEach((column, index) => {
      const cell = (row[at[index]] ?? '').trim()
      if (cell === '') { blank += 1; return }
      const value = Number(cell)
      if (!Number.isFinite(value)) {
        problems.push(`${name}, ${column.header || 'value'}: “${cell}” is not a number.`)
        return
      }
      if (!column.ok) return
      readings.push({
        assignment: animal.id,
        group: animal.group,
        group_label: animal.group_label,
        uid: animal.mouse_uid,
        x: column.x,
        value,
      })
    })
  }

  const missing = animals.filter((a) => !seen.has(a.mouse_uid.trim().toLowerCase()))
  if (missing.length > 0 && problems.length === 0) {
    // Not an error. Half a cohort weighed on a Tuesday is an ordinary morning.
    problems.push(`Not in this file, so unchanged: ${missing.map((a) => a.mouse_uid).join(', ')}.`)
  }

  return { readings, columns, problems, blank }
}

/** Whether the problems found are fatal, or just things worth reading before saving. */
export function blocking(problems: string[]): string[] {
  return problems.filter((problem) => !problem.startsWith('Not in this file'))
}
