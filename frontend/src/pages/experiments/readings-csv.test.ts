import { describe, expect, it } from 'vitest'
import type { Assignment } from '../../api'
import { blocking, matchReadings, parseGrid } from './readings-csv'

const animals = [
  { id: 10, group: 1, group_label: 'Vehicle', mouse_uid: 'SYN-01' },
  { id: 11, group: 2, group_label: 'Treated', mouse_uid: 'SYN-02' },
] as unknown as Assignment[]

const match = (text: string, shape: 'longitudinal' | 'curve' | 'endpoint') =>
  matchReadings(parseGrid(text), { animals, shape })

describe('parseGrid', () => {
  it('reads a comma file', () => {
    const grid = parseGrid('animal,2026-12-11\nSYN-01,24.3\n')
    expect(grid.header).toEqual(['animal', '2026-12-11'])
    expect(grid.rows).toEqual([['SYN-01', '24.3']])
  })

  it('reads what a spreadsheet pastes, which is tabs', () => {
    const grid = parseGrid('animal\t0\t30\nSYN-01\t96\t232')
    expect(grid.header).toEqual(['animal', '0', '30'])
    expect(grid.rows[0]).toEqual(['SYN-01', '96', '232'])
  })

  it('keeps a quoted comma inside its field', () => {
    const grid = parseGrid('animal,note\n"SYN-01","fasted, 6 h"')
    expect(grid.rows[0]).toEqual(['SYN-01', 'fasted, 6 h'])
  })

  it('ignores blank lines, which every exported file has at the end', () => {
    expect(parseGrid('animal,value\nSYN-01,32\n\n\n').rows).toHaveLength(1)
  })
})

describe('matchReadings', () => {
  it('turns a week of weights into readings with their dates', () => {
    const result = match('animal,2026-12-11,2026-12-12\nSYN-01,24.3,24.6\nSYN-02,25.1,25.4\n',
                         'longitudinal')
    expect(blocking(result.problems)).toEqual([])
    expect(result.readings).toHaveLength(4)
    expect(result.readings[0]).toMatchObject({ assignment: 10, x: '2026-12-11', value: 24.3 })
  })

  it('reads minutes off a GTT header, with or without the word', () => {
    const result = match('animal,0,15 min,30\nSYN-01,96,268,232\n', 'curve')
    expect(blocking(result.problems)).toEqual([])
    expect(result.readings.map((r) => r.x)).toEqual([0, 15, 30])
  })

  it('refuses a date it cannot read rather than guessing the order', () => {
    // 11/12/2026 is two different days depending on which side of the Atlantic wrote it.
    const result = match('animal,11/12/2026\nSYN-01,24.3\n', 'longitudinal')
    expect(blocking(result.problems)[0]).toMatch(/not a date/i)
  })

  it('stops on an animal that is not on the study', () => {
    const result = match('animal,2026-12-11\nSYN-99,24.3\n', 'longitudinal')
    expect(blocking(result.problems)[0]).toMatch(/SYN-99 is not an animal on this study/)
    expect(result.readings).toHaveLength(0)
  })

  it('stops on a cell that is not a number', () => {
    const result = match('animal,2026-12-11\nSYN-01,dead\n', 'longitudinal')
    expect(blocking(result.problems)[0]).toMatch(/“dead” is not a number/)
  })

  it('stops when one animal appears twice, instead of picking a row', () => {
    const result = match('animal,2026-12-11\nSYN-01,24.3\nSYN-01,25.9\n', 'longitudinal')
    expect(blocking(result.problems)[0]).toMatch(/more than one row/)
  })

  it('counts blanks instead of reading them as zero', () => {
    const result = match('animal,2026-12-11,2026-12-12\nSYN-01,24.3,\nSYN-02,,\n', 'longitudinal')
    expect(result.readings).toHaveLength(1)
    expect(result.blank).toBe(3)
  })

  it('mentions animals the file leaves out without calling it an error', () => {
    const result = match('animal,2026-12-11\nSYN-01,24.3\n', 'longitudinal')
    expect(blocking(result.problems)).toEqual([])
    expect(result.problems[0]).toMatch(/Not in this file, so unchanged: SYN-02/)
  })

  it('takes one column for an endpoint and says so if there are more', () => {
    const good = match('animal,value\nSYN-01,32\nSYN-02,71\n', 'endpoint')
    expect(blocking(good.problems)).toEqual([])
    expect(good.readings.map((r) => r.x)).toEqual([null, null])

    const bad = match('animal,value,again\nSYN-01,32,33\nSYN-02,71,70\n', 'endpoint')
    expect(blocking(bad.problems)[0]).toMatch(/one value per animal/)
  })

  it('matches an animal however the typist capitalised it', () => {
    const result = match('animal,value\n syn-01 ,32\n', 'endpoint')
    expect(result.readings[0]).toMatchObject({ assignment: 10, value: 32 })
  })

  it('reads a filled sheet typed up with its own # , Group, Cage and Notes columns', () => {
    // This is the sheet the app prints. If the upload could not read it back, the printed
    // headings would be a promise the app does not keep.
    const result = match(
      '#,animal,Group,Cage,2026-12-11,2026-12-12,Notes\n'
      + '1,SYN-01,Vehicle,C-1,24.3,24.6,fine\n'
      + '2,SYN-02,Treated,C-1,25.1,25.4,\n', 'longitudinal')
    expect(blocking(result.problems)).toEqual([])
    expect(result.readings).toHaveLength(4)
    expect(result.columns.map((c) => c.header)).toEqual(['2026-12-11', '2026-12-12'])
  })

  it('finds the animal column even when it is not the first', () => {
    const result = match('#,Cage,animal,value\n1,C-1,SYN-01,32\n', 'endpoint')
    expect(blocking(result.problems)).toEqual([])
    expect(result.readings[0]).toMatchObject({ assignment: 10, value: 32 })
  })

  it('says so when a file has an animal column and nothing else', () => {
    expect(blocking(match('animal,Group\nSYN-01,Vehicle\n', 'endpoint').problems)[0])
      .toMatch(/No value columns/)
  })

  it('says plainly when there is nothing under the headings', () => {
    expect(blocking(match('animal,value\n', 'endpoint').problems)[0]).toMatch(/Nothing to read/)
  })
})
