// What the dashboard must not do: show a colour with no label, hide the numbers behind a picture,
// invent a band for an animal with no birthday, or flag a cage the task list has not.

import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import OverviewPanels from './Overview'
import type { Overview } from '../../api'

const BASE: Overview = {
  as_of: '2026-12-11',
  policy: {
    wean_age_days: 21,
    wean_latest_age_days: 28,
    min_breeding_age_days: 42,
    female_retire_age_days: 240,
    max_adults_per_cage: 5,
  },
  totals: { mice_alive: 13, active_cages: 7, active_matings: 3, nursing_litters: 3, open_tasks: 8 },
  by_age: [
    { key: 'preweaning', label: 'Pre-weaning (under P21)', M: 0, F: 0, U: 0, n: 0 },
    { key: 'weanling', label: 'Weanling (P21–P41)', M: 0, F: 0, U: 0, n: 0 },
    { key: 'adult', label: 'Adult (P42–P239)', M: 5, F: 7, U: 0, n: 12 },
    { key: 'aged', label: 'Aged (P240 and over)', M: 0, F: 1, U: 0, n: 1 },
  ],
  by_sex: [{ label: 'F', n: 8 }, { label: 'M', n: 5 }],
  by_strain: [{ label: 'B6-Dele1 fl (demo)', n: 8 }, { label: 'C57BL/6J', n: 5 }],
  cages: {
    cages: 7, empty: 1, at_limit: 0, over_limit: 0, housed: 13, places: 35, default_limit: 5,
    occupancy: [
      { label: '0 animals', animals: 0, n: 1 },
      { label: '1 animal', animals: 1, n: 1 },
      { label: '2 animals', animals: 2, n: 3 },
    ],
  },
  weaning: [{
    litter: 2, cage: 'C-00006', cage_id: 6, birth_date: '2026-11-16', age_days: 25,
    pups: 6, due_on: '2026-12-07', stage: 'due',
  }],
  at_risk: [{
    cage: 'C-00006', cage_id: 6, priority: 4,
    reasons: [{ task: 3, title: 'Cage C-00006 has 2 unweaned litters; wean the older one', priority: 3 }],
  }],
}

function show(data: Partial<Overview> = {}) {
  return render(
    <MemoryRouter>
      <OverviewPanels data={{ ...BASE, ...data }} />
    </MemoryRouter>,
  )
}

afterEach(cleanup)

describe('the dashboard', () => {
  it('leads with the headline counts', () => {
    show()
    expect(screen.getByText('13')).toBeInTheDocument()
    expect(screen.getByText('animals alive')).toBeInTheDocument()
  })

  it('labels each age band with the policy numbers that drew it', () => {
    show()
    expect(screen.getByText('Adult (P42–P239)')).toBeInTheDocument()
  })

  it('names a series in the legend rather than leaving colour to do the work', () => {
    show()
    expect(screen.getByText('Female')).toBeInTheDocument()
    expect(screen.getByText('Male')).toBeInTheDocument()
  })

  it('leaves a series out of the legend when no animal is in it', () => {
    show()
    expect(screen.queryByText('Not recorded')).not.toBeInTheDocument()
  })

  it('names the unrecorded series once some animals are in it', () => {
    show({
      by_age: [...BASE.by_age,
        { key: 'unknown', label: 'Age not recorded', M: 0, F: 0, U: 3, n: 3 }],
    })
    expect(screen.getByText('Not recorded')).toBeInTheDocument()
  })

  it('shows an animal with no birthday as unrecorded, not as an adult', () => {
    show({
      by_age: [{ key: 'adult', label: 'Adult (P42–P239)', M: 0, F: 0, U: 0, n: 0 },
               { key: 'unknown', label: 'Age not recorded', M: 1, F: 1, U: 0, n: 2 }],
    })
    expect(screen.getByText('Age not recorded')).toBeInTheDocument()
  })

  it('puts every chart one click away from its numbers', () => {
    show()
    const panel = screen.getByRole('heading', { name: 'Animals by age' }).closest('section')!
    fireEvent.click(within(panel).getByRole('button', { name: 'Table' }))
    const table = within(panel).getByRole('table')
    expect(within(table).getByRole('columnheader', { name: 'Female' })).toBeInTheDocument()
  })

  it('reports how full the racks are with both numbers, not just a percentage', () => {
    show()
    expect(screen.getByText(/13 animals in 35 places/)).toBeInTheDocument()
    expect(screen.getByText(/37% full/)).toBeInTheDocument()
  })

  it('says which limit stood in when a cage had none of its own', () => {
    show()
    expect(screen.getByText(/A cage with no limit of its own counts 5/)).toBeInTheDocument()
  })

  it('counts a crowded cage as over rather than hiding it at full', () => {
    show({ cages: { ...BASE.cages, over_limit: 2, housed: 40, places: 35 } })
    const footnote = screen.getByText(/over$/).closest('p')!
    expect(footnote.textContent).toContain('2')
  })

  it('lists what is due for weaning with its stage', () => {
    show()
    expect(screen.getByText('due')).toBeInTheDocument()
    expect(screen.getByText('P25')).toBeInTheDocument()
  })

  it('links a wean row to the cage it is in', () => {
    show()
    // The same cage is also on the at-risk list, so scope the search to the wean panel.
    const panel = screen.getByRole('heading', { name: 'Weaning this week' }).closest('section')!
    expect(within(panel).getByRole('link', { name: 'C-00006' }))
      .toHaveAttribute('href', '/cages/C-00006')
  })

  it('explains an empty wean list in the lab own numbers', () => {
    show({ weaning: [] })
    expect(screen.getByText(/from P18, and count as overdue after P28/)).toBeInTheDocument()
  })

  it('gives every reason a cage was flagged, not just the first', () => {
    show({
      at_risk: [{
        cage: 'C-00006', cage_id: 6, priority: 4,
        reasons: [
          { task: 1, title: 'Two unweaned litters', priority: 3 },
          { task: 2, title: 'Over its limit', priority: 4 },
        ],
      }],
    })
    expect(screen.getByText('Two unweaned litters')).toBeInTheDocument()
    expect(screen.getByText('Over its limit')).toBeInTheDocument()
  })

  it('says plainly that an empty risk list means the rules flagged nothing', () => {
    show({ at_risk: [] })
    expect(screen.getByText(/never flags a cage the task list has not/)).toBeInTheDocument()
  })
})
