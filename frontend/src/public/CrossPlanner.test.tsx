// The planner page itself: it renders, the presets work, and the plan figures are the ones the
// arithmetic module produces. The maths has its own tests in crosses.test.ts; this is about the
// wiring between the two not being quietly wrong.

import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import CrossPlanner from './CrossPlanner'

afterEach(cleanup)

function open() {
  return render(<MemoryRouter><CrossPlanner /></MemoryRouter>)
}

describe('the cross planner page', () => {
  it('opens on the conditional knockout and draws a square per allele', () => {
    open()
    expect(screen.getByRole('heading', { name: 'Cross planner' })).toBeTruthy()
    // Two loci in the preset, so two Punnett squares.
    expect(document.querySelectorAll('.punnett')).toHaveLength(2)
  })

  it('shows the quarter that are conditional knockouts', () => {
    open()
    const table = document.querySelector('.outcome-table') as HTMLElement
    const rows = within(table).getAllByRole('row').slice(1)
    const cko = rows.find((row) => {
      const text = row.textContent || ''
      return text.includes('fl/fl') && text.includes('Cre/0')
    })
    expect(cko?.textContent).toContain('25.0%')
  })

  it('works out the breeding once a target is ticked', () => {
    open()
    const table = document.querySelector('.outcome-table') as HTMLElement
    const rows = within(table).getAllByRole('row').slice(1)
    const cko = rows.find((row) => (row.textContent || '').includes('fl/fl')
      && (row.textContent || '').includes('Cre/0')) as HTMLElement
    fireEvent.click(within(cko).getByRole('checkbox'))

    const figures = [...document.querySelectorAll('.plan-figure')].map((f) => f.textContent || '')
    // 8 wanted at 1 in 4: 32 pups on average, 50 for 95% confidence, 8 litters of 7.
    expect(figures.some((f) => f.includes('32'))).toBe(true)
    expect(figures.some((f) => f.includes('50'))).toBe(true)
    expect(figures.some((f) => f.includes('8') && f.includes('litters'))).toBe(true)
  })

  it('warns that the dam carrying Cre can delete in the germ line', () => {
    open()
    expect(document.querySelector('.problem-list')?.textContent).toContain('germ line')
  })

  it('switching preset changes the cross', () => {
    open()
    fireEvent.click(screen.getByRole('button', { name: /Backcross to wild-type/ }))
    expect(document.querySelectorAll('.punnett')).toHaveLength(1)
    const table = document.querySelector('.outcome-table') as HTMLElement
    expect(table.textContent).toContain('ko/+')
  })

  it('separates the sexes only when asked', () => {
    open()
    const header = () => (document.querySelector('.outcome-table thead') as HTMLElement).textContent
    expect(header()).not.toContain('Sex')
    fireEvent.click(screen.getByLabelText(/Count males and females separately/))
    expect(header()).toContain('Sex')
  })

  it('says plainly that nothing is sent anywhere', () => {
    open()
    expect(document.body.textContent).toContain('not transmitted, stored or logged')
  })

  it('keeps the X-linked preset legal: the sire has a Y', () => {
    open()
    fireEvent.click(screen.getByRole('button', { name: /X-linked carrier dam/ }))
    // No 'stop' problem means the setup is consistent.
    expect(document.querySelector('.problem-list li.stop')).toBeNull()
    expect(document.querySelector('.outcome-table')?.textContent).toContain('/Y')
  })
})
