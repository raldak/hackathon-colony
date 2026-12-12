// The masthead. Small, but it is the one thing on every page, and the fallbacks matter: a
// deployment that sets a logo path wrong should show its name, not a broken-image icon.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const site = vi.hoisted(() => ({ value: {} as Record<string, string> }))
vi.mock('./api', () => ({ api: () => Promise.resolve(site.value) }))

// The module caches its fetch for the session, so each test needs a fresh copy of it.
async function open(info: Record<string, string>) {
  site.value = info
  vi.resetModules()
  const { default: Brand } = await import('./Brand')
  return render(<MemoryRouter><Brand /></MemoryRouter>)
}

beforeEach(() => { site.value = {} })
afterEach(cleanup)

describe('the masthead', () => {
  it('shows the name as a wordmark when no logo is set', async () => {
    await open({ name: 'Vivarium', logo_url: '' })
    await waitFor(() => expect(screen.getByText('Vivarium')).toBeTruthy())
    expect(document.querySelector('.brand-logo')).toBeNull()
  })

  it('shows the logo when one is set, labelled with the name', async () => {
    await open({ name: 'Vivarium', logo_url: '/logo.svg' })
    // waitFor only retries when the callback throws, so the assertion has to be inside it.
    const logo = await waitFor(() => {
      const found = document.querySelector('.brand-logo') as HTMLImageElement | null
      expect(found).not.toBeNull()
      return found!
    })
    expect(logo.getAttribute('src')).toBe('/logo.svg')
    // "logo" as alt text tells a screen-reader listener nothing; the name tells them where
    // they are.
    expect(logo.getAttribute('alt')).toBe('Vivarium')
  })

  it('falls back to the name if the image cannot be loaded', async () => {
    await open({ name: 'Vivarium', logo_url: '/missing.svg' })
    const logo = await waitFor(() => {
      const found = document.querySelector('.brand-logo') as HTMLImageElement | null
      expect(found).not.toBeNull()
      return found!
    })
    fireEvent.error(logo)
    expect(screen.getByText('Vivarium')).toBeTruthy()
    expect(document.querySelector('.brand-logo')).toBeNull()
  })

  it('links home', async () => {
    await open({ name: 'Vivarium', logo_url: '' })
    await waitFor(() => expect(screen.getByRole('link').getAttribute('href')).toBe('/'))
  })
})
