// Tube labels, sized for a cryovial and printed on a plain sheet.
//
// What goes on a label is decided by what a freezer does to it. Ink fades, tape lifts, and the
// person reading it in two years is not the person who wrote it, so the label carries the three
// things that make a tube recoverable on its own — the sample ID, the animal, and the tissue —
// and the date in small type underneath. Everything else lives in the database, where the sample
// ID will find it.
//
// The sample ID leads because it is the only thing guaranteed unique in the lab. The animal is
// second because it is what someone actually searches for when a tube turns up unlabelled in a
// box next to this one.
//
// Deliberately not a barcode image: a 2D code printed at this size by an office laser and then
// frosted over is a worse identifier than text a person can read, and the app already stores a
// barcode field for labs that have a proper label printer.

import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, withParams, type Page, type StudySample } from '../../api'
import { useSession } from '../../session'

const PER_SHEET = 40

export default function Labels() {
  const { lab } = useSession()
  const [params] = useSearchParams()
  const ids = (params.get('ids') ?? '').split(',').map((part) => part.trim()).filter(Boolean)

  const samples = useQuery({
    queryKey: ['labels', lab?.id, ids.join(',')],
    queryFn: () => api<Page<StudySample>>(withParams('/api/samples/', { lab: lab?.id, page_size: 500 })),
    enabled: !!lab && ids.length > 0,
  })

  useEffect(() => {
    document.title = 'Tube labels'
  }, [])

  const wanted = new Set(ids)
  const rows = (samples.data?.results ?? []).filter((sample) => wanted.has(String(sample.id)))
  const sheets = Math.ceil(rows.length / PER_SHEET)

  if (ids.length === 0) {
    return (
      <p className="muted">
        Nothing to print. Labels are made from a collection — start one from{' '}
        <Link to="/samples/collect">Collect from a cage</Link>.
      </p>
    )
  }

  return (
    <div className="stack label-page">
      <header className="page-head no-print">
        <h1>Tube labels</h1>
        <div className="row">
          <button type="button" onClick={() => window.print()}>Print</button>
          <Link to="/samples" className="button-link">Back to samples</Link>
        </div>
      </header>

      <p className="muted no-print">
        {rows.length} label{rows.length === 1 ? '' : 's'} on {sheets} sheet{sheets === 1 ? '' : 's'}.
        Print at 100% — any scaling changes the label size. Check one against a vial before
        printing the rest.
      </p>

      {samples.isLoading && <p className="muted no-print">Loading…</p>}
      {!samples.isLoading && rows.length === 0 && (
        <p className="error no-print" role="alert">
          None of those samples is in this workspace.
        </p>
      )}

      <div className="label-sheet">
        {rows.map((sample) => (
          <div className="label" key={sample.id}>
            <span className="label-uid">{sample.uid}</span>
            {/* Animal and tissue share a line so a long sample ID can have two without
                pushing the date off the label — the date is what tells you which round a
                tube came from when two look alike. */}
            <span className="label-line">{sample.mouse_uid} · {sample.tissue}</span>
            <span className="label-date">{sample.collected_at.slice(0, 10)}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
