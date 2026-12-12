// The nav menus. Every browser-only bug so far has been one the suite could not see, and a menu
// that will not open is exactly that kind of bug.

import { describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import Menu, { type MenuItem } from './Menu'

const ITEMS: MenuItem[] = [
  { to: '/cages', label: 'View cages' },
  { to: '/cages/genotyping', label: 'Submit genotyping results', hint: 'A file, or a gel' },
]

afterEach(cleanup)   // this suite renders the same menu repeatedly; without it they pile up

function show(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Menu label="Cages" base="/cages" items={ITEMS} />
    </MemoryRouter>,
  )
}

describe('a nav menu', () => {
  it('stays shut until it is clicked', () => {
    show()
    expect(screen.queryByRole('menu')).toBeNull()
    expect(screen.getByRole('button', { name: /Cages/ })).toHaveAttribute('aria-expanded', 'false')
  })

  it('opens on a click and shows every destination', () => {
    show()
    fireEvent.click(screen.getByRole('button', { name: /Cages/ }))
    expect(screen.getByRole('menu')).toBeTruthy()
    expect(screen.getByRole('menuitem', { name: /View cages/ })).toHaveAttribute('href', '/cages')
    expect(screen.getByRole('menuitem', { name: /Submit genotyping results/ }))
      .toHaveAttribute('href', '/cages/genotyping')
  })

  it('closes on Escape, so it does not sit over the page', () => {
    show()
    fireEvent.click(screen.getByRole('button', { name: /Cages/ }))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('marks itself as where you are when you are inside it', () => {
    show('/cages/genotyping')
    expect(screen.getByRole('button', { name: /Cages/ }).className).toContain('here')
  })

  it('does not claim you are there when you are somewhere else', () => {
    show('/studies')
    expect(screen.getByRole('button', { name: /Cages/ }).className).not.toContain('here')
  })
})
