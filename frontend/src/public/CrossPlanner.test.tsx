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

  it('works out the breeding for the target the preset arrives with', () => {
    open()
    // The conditional knockout is ticked on arrival, so the figures are already there.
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

describe('the parents panel', () => {
  it('shows the two parents as a matched pair', () => {
    open()
    expect(document.querySelector('.parent-card.sire')).toBeTruthy()
    expect(document.querySelector('.parent-card.dam')).toBeTruthy()
    // Both cards offer a genotype per locus, so the layout cannot go lopsided.
    const sireFields = document.querySelectorAll('.parent-card.sire select')
    const damFields = document.querySelectorAll('.parent-card.dam select')
    expect(sireFields.length).toBe(damFields.length)
    expect(sireFields.length).toBe(2)
  })

  it('writes the cross out the way it goes on a cage card', () => {
    open()
    expect(document.querySelector('.cross-line')?.textContent)
      .toContain('fl/fl ; 0/0')
  })

  it('swaps the parents round', () => {
    open()
    fireEvent.click(screen.getByRole('button', { name: /Swap sire and dam/ }))
    const line = document.querySelector('.cross-line')?.textContent || ''
    // The Cre was on the dam; after the swap it is on the sire.
    expect(line.indexOf('Cre/0')).toBeLessThan(line.indexOf('fl/fl ; 0/0'))
  })

  it('swapping clears the germ-line warning, because it is about the dam', () => {
    open()
    expect(document.querySelector('.problem-list')?.textContent).toContain('germ line')
    fireEvent.click(screen.getByRole('button', { name: /Swap sire and dam/ }))
    expect(document.querySelector('.problem-list')?.textContent || '').not.toContain('germ line')
  })
})

describe('suggesting a better cross', () => {
  it('pre-ticks what the preset is usually run to get', () => {
    open()
    // The conditional knockout preset lands on a worked plan, not an empty one.
    expect(document.querySelectorAll('.outcome-table tbody tr.picked').length).toBeGreaterThan(0)
    expect(document.querySelector('.plan-result')).toBeTruthy()
  })

  it('offers a cross that does better, and says how much better', () => {
    open()
    const panel = [...document.querySelectorAll('section')]
      .find((s) => s.textContent?.includes('Crosses that give the same pups'))
    expect(panel).toBeTruthy()
    expect(panel?.textContent).toContain('100.0%')
  })

  it('applies a suggestion when you pick it', () => {
    open()
    const before = document.querySelector('.cross-line')?.textContent
    const use = screen.getAllByRole('button', { name: 'Use this' })[0]
    fireEvent.click(use)
    expect(document.querySelector('.cross-line')?.textContent).not.toBe(before)
    // The plan recomputes against the new parents rather than keeping the old share.
    expect(document.querySelector('.plan-figure')?.textContent).toContain('100.0%')
  })

  it('warns that a 100% cross leaves you no littermate controls', () => {
    open()
    expect(document.body.textContent).toContain('no littermate controls')
  })
})
