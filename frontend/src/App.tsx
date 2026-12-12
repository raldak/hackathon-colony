import { useState, type FormEvent } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import CageList from './pages/cages/CageList'
import AddCage from './pages/cages/AddCage'
import CagePage from './pages/CagePage'
import Dashboard from './pages/Dashboard'
import ImportList from './pages/imports/ImportList'
import ImportReview from './pages/imports/ImportReview'
import LineExplorer from './pages/LineExplorer'
import ExperimentList from './pages/experiments/ExperimentList'
import StudyPage from './pages/experiments/StudyPage'
import SampleList from './pages/samples/SampleList'
import StrainFinder from './pages/strains/StrainFinder'
import PkAssistant from './pages/pk/PkAssistant'
import PublicSite from './public/PublicSite'
import About from './public/About'
import Contact from './public/Contact'
import Help from './public/Help'
import Resources from './public/Resources'
import { useSession } from './session'

export default function App() {
  const { session, loading } = useSession()
  if (loading) return <p className="center muted">Loading…</p>
  // Not signed in: the public site, which includes the sign-in form as one of its pages.
  if (!session?.authenticated) return <PublicSite />
  return (
    <>
      <Header />
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/cages" element={<CageList />} />
          <Route path="/cages/new" element={<AddCage />} />
          <Route path="/cages/:barcode" element={<CagePage />} />
          <Route path="/imports" element={<ImportList />} />
          <Route path="/imports/:id" element={<ImportReview />} />
          <Route path="/lines" element={<LineExplorer />} />
          <Route path="/studies" element={<ExperimentList />} />
          <Route path="/studies/:id" element={<StudyPage />} />
          <Route path="/samples" element={<SampleList />} />
          <Route path="/strains" element={<StrainFinder />} />
          <Route path="/pk" element={<PkAssistant />} />
          <Route path="/help" element={<Help />} />
          <Route path="/about" element={<About />} />
          <Route path="/resources" element={<Resources />} />
          <Route path="/contact" element={<Contact />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <SiteFooter />
    </>
  )
}

// The same pages the public site has, reachable once you are signed in. Someone who hits a bug on
// a study screen should not have to sign out to report it.
function SiteFooter() {
  return (
    <footer className="app-foot">
      <nav aria-label="Information">
        <Link to="/resources">How to use it</Link>
        <Link to="/about">About</Link>
        <Link to="/help">Report a problem</Link>
        <Link to="/contact">Contact</Link>
      </nav>
      <p className="muted small">
        Research record-keeping. It does not decide anything about animal welfare or protocol
        limits; those stay with the people responsible for them.
      </p>
    </footer>
  )
}

function Header() {
  const { session, lab, setLabId, logout } = useSession()
  const species = lab?.species_info
  const labs = session?.authenticated ? session.labs : []
  return (
    <header className="topbar">
      <Link to="/" className="brand">Colony</Link>
      <nav aria-label="Main">
        <NavLink to="/" end>Tasks</NavLink>
        <NavLink to="/cages">Cages</NavLink>
        <NavLink to="/imports">Import</NavLink>
        <NavLink to="/studies">Studies</NavLink>
        <NavLink to="/samples">Samples</NavLink>
        {species?.line_explorer && <NavLink to="/lines">Lines</NavLink>}
        <NavLink to="/strains">Strains</NavLink>
        <NavLink to="/pk">PK</NavLink>
      </nav>
      <CageJump />
      <div className="topbar-right">
        {labs.length > 1 ? (
          <label>
            <span className="visually-hidden">Lab</span>
            <select value={lab?.id} onChange={(event) => setLabId(Number(event.target.value))}>
              {labs.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name} · {option.species_info.plural}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <span className="muted">{lab?.name}{species ? ` · ${species.plural}` : ''}</span>
        )}
        <button type="button" className="secondary" onClick={logout}>Sign out</button>
      </div>
    </header>
  )
}

// Type or scan a cage card barcode to open the cage. A USB/Bluetooth barcode
// scanner types the code and presses Enter, so this works with one too.
function CageJump() {
  const [code, setCode] = useState('')
  const navigate = useNavigate()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    const barcode = code.trim()
    if (barcode) {
      navigate(`/cages/${encodeURIComponent(barcode)}`)
      setCode('')
    }
  }
  return (
    <form className="cage-jump" onSubmit={submit} role="search">
      <label htmlFor="cage-jump" className="visually-hidden">Cage barcode</label>
      <input id="cage-jump" placeholder="Scan or type cage…" value={code} onChange={(e) => setCode(e.target.value)}
        autoComplete="off" />
      <button type="submit">Open</button>
    </form>
  )
}
