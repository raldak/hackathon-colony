import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, csrfToken, errorMessage, withParams } from './api'

describe('csrfToken', () => {
  it('reads the csrftoken cookie', () => {
    expect(csrfToken('sessionid=abc; csrftoken=tok%3D1; other=x')).toBe('tok=1')
  })
  it('is empty when there is no cookie', () => {
    expect(csrfToken('sessionid=abc')).toBe('')
  })
})

describe('errorMessage', () => {
  it('uses the server detail', () => {
    expect(errorMessage({ detail: 'litter L-0002 is already weaned' }, 'x')).toBe('litter L-0002 is already weaned')
  })
  it('flattens field errors', () => {
    expect(errorMessage({ males: ['must be at least 0'], non_field_errors: ['bad'] }, 'x'))
      .toBe('males: must be at least 0; bad')
  })
  it('falls back when the body is empty', () => {
    expect(errorMessage(null, 'Request failed (500)')).toBe('Request failed (500)')
  })
})

describe('withParams', () => {
  it('drops empty values', () => {
    expect(withParams('/api/mice/', { lab: 1, cage: 'C-1', status: undefined, q: '' })).toBe('/api/mice/?lab=1&cage=C-1')
  })
})

describe('api', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('sends the CSRF token on writes and surfaces the server message on errors', async () => {
    document.cookie = 'csrftoken=abc123'
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'weaning 9 pups, but only 6 were born alive' }), { status: 400 }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const call = api('/api/litters/1/wean/', { method: 'POST', body: { males: 5, females: 4 } })
    await expect(call).rejects.toBeInstanceOf(ApiError)
    await expect(call).rejects.toThrow('weaning 9 pups, but only 6 were born alive')
    const [, init] = fetchMock.mock.calls[0]
    expect(init.headers['X-CSRFToken']).toBe('abc123')
    expect(init.body).toBe(JSON.stringify({ males: 5, females: 4 }))
  })

  it('does not send a CSRF header on reads', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('{"results": []}', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await api('/api/tasks/')
    expect(fetchMock.mock.calls[0][1].headers['X-CSRFToken']).toBeUndefined()
  })
})
