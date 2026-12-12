// What a person sees before signing in: the public pages, and the sign-in form itself.
//
// Signing in is a route here rather than the whole screen, so someone who is not logged in can
// still read About, Resources, Help and Contact — including the person who cannot sign in and
// needs to report that.

import { useEffect, useState } from 'react'
import { Link, NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { api, type SiteInfo } from '../api'
import Login from '../pages/Login'
import About from './About'
import Contact from './Contact'
import CrossPlanner from './CrossPlanner'
import Help from './Help'
import Home from './Home'
import Resources from './Resources'

export default function PublicSite() {
  const [site, setSite] = useState<SiteInfo | null>(null)
  useEffect(() => { api<SiteInfo>('/api/site-info/').then(setSite).catch(() => setSite(null)) }, [])
  const name = site?.name || 'Colony'

  return (
    <div className="public">
      <header className="topbar public-bar">
        <Link to="/" className="brand">{name}</Link>
        <nav aria-label="Main">
          <NavLink to="/" end>Home</NavLink>
          <NavLink to="/about">About</NavLink>
          <NavLink to="/tools/crosses">Cross planner</NavLink>
          <NavLink to="/resources">Resources</NavLink>
          <NavLink to="/help">Help</NavLink>
          <NavLink to="/contact">Contact</NavLink>
        </nav>
        <div className="topbar-right">
          <Link className="button" to="/login">Sign in</Link>
        </div>
      </header>

      <main>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/about" element={<About />} />
          <Route path="/tools/crosses" element={<CrossPlanner />} />
          <Route path="/resources" element={<Resources />} />
          <Route path="/help" element={<Help />} />
          <Route path="/contact" element={<Contact />} />
          <Route path="/login" element={<Login />} />
          {/* Anything else is a page that needs an account: send them to sign in. */}
          <Route path="*" element={<Navigate to="/login" replace />} />
        </Routes>
      </main>

      <footer className="public-foot">
        <p>
          {name}{site?.institution ? ` · ${site.institution}` : ''} ·{' '}
          <Link to="/about">About</Link> · <Link to="/help">Report a problem</Link>
        </p>
        <p className="muted small">
          Research record-keeping software. It does not decide anything about animal welfare or
          protocol limits; those stay with the people responsible for them.
        </p>
      </footer>
    </div>
  )
}
