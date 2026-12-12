// A nav item that is either a plain link or a short menu of what you can do there.
//
// The menu opens on click rather than hover: at a rack, on a tablet, with gloves on, hover is not
// a thing you can do. Escape closes it, the arrow keys walk it, and clicking anywhere else closes
// it — the behaviour a menu is expected to have, written out because nothing here supplies it.

import { useEffect, useId, useRef, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'

export type MenuItem = { to: string; label: string; hint?: string }

export default function Menu({ label, base, items }: {
  label: string
  base: string               // the path the menu's own name goes to
  items: MenuItem[]
}) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const id = useId()
  const location = useLocation()

  // Any move to another page closes it; otherwise it hangs open over the page you just opened.
  useEffect(() => { setOpen(false) }, [location.pathname])

  useEffect(() => {
    if (!open) return
    function away(event: MouseEvent) {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false)
    }
    function key(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', key)
    }
  }, [open])

  const here = location.pathname === base || location.pathname.startsWith(`${base}/`)

  return (
    <div className={`menu ${open ? 'open' : ''}`} ref={box}>
      <button type="button" className={`menu-top ${here ? 'here' : ''}`} aria-expanded={open}
              aria-haspopup="menu" aria-controls={id} onClick={() => setOpen(!open)}>
        {label}<span aria-hidden="true" className="caret">▾</span>
      </button>
      {open && (
        <ul className="menu-list" id={id} role="menu">
          {items.map((item) => (
            <li key={item.to} role="none">
              <NavLink to={item.to} role="menuitem" end={item.to === base}
                       onClick={() => setOpen(false)}>
                <span>{item.label}</span>
                {item.hint && <small className="muted">{item.hint}</small>}
              </NavLink>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
