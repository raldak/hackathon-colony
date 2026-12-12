// What is due now, and an optional desktop reminder for it.
//
// A word about the reminders, because it is easy to oversell them. These are browser
// notifications: they appear while this app is open in a tab, from this device, and they are
// off until the person turns them on. They are not push notifications — there is no service
// worker, no push service, and nothing reaches a phone that has the app closed. Saying "push
// notifications" of this would be a lie someone would discover on the morning a wean was missed,
// so the button says what it does: "Remind me while this is open".
//
// Honest sends only: one notification per task per day, and nothing at all if the list is empty.
// A reminder that fires on every poll is one people turn off within an hour, and then the
// reminders that matter are off too.

import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { DueTask } from '../../api'

const SEEN_KEY = 'colony.reminded'

type Permission = 'default' | 'granted' | 'denied' | 'unsupported'

function permission(): Permission {
  if (typeof Notification === 'undefined') return 'unsupported'
  return Notification.permission as Permission
}

/** Tasks already announced today, so reopening the tab does not re-announce them. */
function alreadySeen(): Set<string> {
  try {
    const raw = JSON.parse(localStorage.getItem(SEEN_KEY) ?? '{}') as { on?: string; ids?: string[] }
    const today = new Date().toISOString().slice(0, 10)
    return raw.on === today ? new Set(raw.ids ?? []) : new Set()
  } catch {
    return new Set()
  }
}

function remember(ids: Set<string>) {
  try {
    localStorage.setItem(SEEN_KEY, JSON.stringify({
      on: new Date().toISOString().slice(0, 10), ids: [...ids],
    }))
  } catch {
    // A browser with storage switched off still gets the on-screen list, which is the part
    // that matters; it just re-announces after a reload.
  }
}

export default function DueSoon({ rows }: { rows: DueTask[] }) {
  const [state, setState] = useState<Permission>(permission)
  const announced = useRef<Set<string> | null>(null)

  useEffect(() => {
    if (state !== 'granted' || rows.length === 0) return
    if (announced.current === null) announced.current = alreadySeen()
    const seen = announced.current
    const fresh = rows.filter((row) => !seen.has(String(row.task)))
    if (fresh.length === 0) return

    // One notification for the lot, not one each: a stack of five is a stack people dismiss
    // without reading.
    const overdue = fresh.filter((row) => row.overdue_days > 0).length
    new Notification(
      overdue ? `${overdue} overdue in the colony` : `${fresh.length} due in the colony`,
      {
        body: fresh.slice(0, 4).map((row) => row.title).join('\n')
          + (fresh.length > 4 ? `\n…and ${fresh.length - 4} more` : ''),
        tag: 'colony-due',
      },
    )
    fresh.forEach((row) => seen.add(String(row.task)))
    remember(seen)
  }, [rows, state])

  async function ask() {
    if (typeof Notification === 'undefined') return
    setState(await Notification.requestPermission() as Permission)
  }

  if (rows.length === 0) {
    return (
      <section className="panel">
        <div className="panel-head"><h2>Nothing due</h2></div>
        <div className="panel-body">
          <p className="empty">No open task is due in the next three days.</p>
        </div>
      </section>
    )
  }

  const overdue = rows.filter((row) => row.overdue_days > 0)

  return (
    <section className="panel due-soon">
      <div className="panel-head">
        <h2>Due now</h2>
        <span className={overdue.length ? 'pill warn' : 'pill'}>
          {overdue.length ? `${overdue.length} overdue` : `${rows.length} coming up`}
        </span>
        {state === 'default' && (
          <button type="button" className="quiet" onClick={ask}>
            Remind me while this is open
          </button>
        )}
        {state === 'denied' && (
          <span className="muted small">
            Reminders are blocked for this site in your browser settings.
          </span>
        )}
        {state === 'granted' && <span className="muted small">Reminders on, in this tab</span>}
      </div>
      <div className="panel-body">
        <ul className="due-list">
          {rows.map((row) => (
            <li key={row.task} className={row.overdue_days > 0 ? 'overdue' : undefined}>
              <span className="due-when">
                {row.overdue_days > 0
                  ? `${row.overdue_days} day${row.overdue_days === 1 ? '' : 's'} late`
                  : row.due_on}
              </span>
              <span className="due-what">
                {row.cage ? <Link to={`/cages/${row.cage}`}>{row.title}</Link> : row.title}
              </span>
              <span className="muted small">
                {row.assigned_to ? row.assigned_to : 'nobody yet'}
              </span>
            </li>
          ))}
        </ul>
        {state === 'granted' && (
          <p className="muted small">
            These appear on this device while the app is open. They are not phone notifications —
            nothing is sent when the tab is closed.
          </p>
        )}
      </div>
    </section>
  )
}
