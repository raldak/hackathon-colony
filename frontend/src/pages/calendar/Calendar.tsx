// A month of the colony: births that happened, weans that are coming, matings set up, protocols
// running out, and every open task that carries a date.
//
// The one thing this page is careful about is the difference between a fact and a prediction. A
// birth happened. A wean date is arithmetic on the lab's weaning age, and an expected litter is
// arithmetic on a gestation figure that is really a range. Both are useful; confusing them is
// how somebody drives in on a Saturday for pups that arrive on Monday. Predicted entries are
// drawn in outline and labelled "expected", and the detail line says which number produced them.
//
// Nothing here is stored. The calendar is computed from the litters, matings, protocols and
// tasks every time it is opened, so it cannot drift out of step with the records the way a
// separate calendar table would.

import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, withParams, type CalendarMonth, type CalendarEntry } from '../../api'
import { useSession } from '../../session'
import DueSoon from './DueSoon'

const KIND_LABEL: Record<string, string> = {
  birth: 'Born',
  wean_due: 'Wean',
  mating_set_up: 'Mating',
  litter_expected: 'Litter expected',
  protocol_expiry: 'Protocol',
  task: 'Task',
}

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function iso(day: Date): string {
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`
}

/** The Monday on or before the first of the month — the grid always starts on a Monday. */
function gridStart(year: number, month: number): Date {
  const first = new Date(year, month, 1)
  const weekday = (first.getDay() + 6) % 7     // 0 = Monday
  return new Date(year, month, 1 - weekday)
}

export default function Calendar() {
  const { lab } = useSession()
  const today = new Date()
  const [cursor, setCursor] = useState({ year: today.getFullYear(), month: today.getMonth() })

  const start = gridStart(cursor.year, cursor.month)
  const days = useMemo(() => Array.from({ length: 42 }, (_, i) => {
    const day = new Date(start)
    day.setDate(start.getDate() + i)
    return day
  }), [start.getTime()])

  const month = useQuery({
    queryKey: ['calendar', lab?.id, iso(days[0]), iso(days[41])],
    queryFn: () => api<CalendarMonth>(withParams('/api/calendar/', {
      lab: lab?.id, from: iso(days[0]), to: iso(days[41]),
    })),
    enabled: !!lab,
    refetchInterval: 120_000,
  })

  const byDay = useMemo(() => {
    const map = new Map<string, CalendarEntry[]>()
    for (const entry of month.data?.entries ?? []) {
      const list = map.get(entry.on) ?? []
      list.push(entry)
      map.set(entry.on, list)
    }
    return map
  }, [month.data])

  const title = new Date(cursor.year, cursor.month, 1)
    .toLocaleDateString(undefined, { month: 'long', year: 'numeric' })

  function shift(by: number) {
    const moved = new Date(cursor.year, cursor.month + by, 1)
    setCursor({ year: moved.getFullYear(), month: moved.getMonth() })
  }

  return (
    <div className="stack">
      <header className="page-head">
        <h1>Calendar</h1>
        <p className="muted">
          Worked out from the records each time you open it, so it cannot drift. Outlined entries
          are expected rather than settled — the detail says which number produced them.
        </p>
      </header>

      {month.data && <DueSoon rows={month.data.due_soon} />}

      <div className="cal-bar">
        <button type="button" className="quiet" onClick={() => shift(-1)}>← Previous</button>
        <h2>{title}</h2>
        <button type="button" className="quiet" onClick={() => shift(1)}>Next →</button>
        <button type="button" className="quiet"
                onClick={() => setCursor({ year: today.getFullYear(), month: today.getMonth() })}>
          Today
        </button>
        {month.isFetching && <span className="muted small">refreshing</span>}
      </div>

      {month.error && <p className="error" role="alert">{(month.error as Error).message}</p>}

      <div className="cal-grid" role="grid" aria-label={`Colony calendar for ${title}`}>
        {WEEKDAYS.map((name) => (
          <div key={name} className="cal-weekday" role="columnheader">{name}</div>
        ))}
        {days.map((day) => {
          const key = iso(day)
          const entries = byDay.get(key) ?? []
          const outside = day.getMonth() !== cursor.month
          return (
            <div key={key} role="gridcell"
                 className={`cal-day${outside ? ' outside' : ''}${key === iso(today) ? ' today' : ''}`}>
              <span className="cal-date">{day.getDate()}</span>
              <ul>
                {entries.map((entry, index) => (
                  <li key={`${entry.kind}-${entry.task ?? index}`}
                      className={`cal-entry ${entry.kind} ${entry.certainty}`}
                      title={`${KIND_LABEL[entry.kind] ?? entry.kind}${entry.detail ? ` — ${entry.detail}` : ''}`}>
                    {entry.cage ? (
                      <Link to={`/cages/${entry.cage}`}>{entry.title}</Link>
                    ) : entry.title}
                    {entry.certainty === 'expected' && (
                      <span className="visually-hidden"> (expected)</span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )
        })}
      </div>

      <ul className="cal-legend">
        <li><span className="key happened" /> Happened — a record</li>
        <li><span className="key expected" /> Expected — worked out from a policy number</li>
      </ul>
    </div>
  )
}
