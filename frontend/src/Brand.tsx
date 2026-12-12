// The app's name and logo, in one place.
//
// Both shells — the public site and the signed-in app — draw their masthead from here, so there
// is exactly one answer to "what is this called" and renaming is a settings change rather than a
// search across the source. Before this, the signed-in header had the name typed into it, which
// is the kind of thing that survives three rebrands and embarrasses someone in a demo.
//
// The logo is optional and stays optional. A deployment with no logo set shows the name as text,
// which is a real design and not a placeholder: plenty of internal tools look better as a
// wordmark than as somebody's first attempt at a mouse silhouette.

import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type SiteInfo } from './api'

// One fetch for the whole session, shared by both shells. /api/site-info/ is small, static per
// deployment and needed on every page, so re-requesting it per mount would be noise.
let cached: Promise<SiteInfo> | null = null

export function useSiteInfo(): SiteInfo | null {
  const [site, setSite] = useState<SiteInfo | null>(null)
  useEffect(() => {
    let live = true
    if (!cached) cached = api<SiteInfo>('/api/site-info/')
    cached.then((value) => { if (live) setSite(value) }).catch(() => { cached = null })
    return () => { live = false }
  }, [])
  return site
}

/**
 * The masthead link.
 *
 * `alt` is the name rather than "logo", because a screen reader announcing "logo" has told the
 * listener nothing. When the image fails to load — a wrong path, a file not deployed — it falls
 * back to the name instead of leaving a broken-image icon where the brand should be.
 */
export default function Brand() {
  const site = useSiteInfo()
  const [imageFailed, setImageFailed] = useState(false)
  const name = site?.name || 'Colony'
  const logo = site?.logo_url

  return (
    <Link to="/" className="brand">
      {logo && !imageFailed ? (
        <img src={logo} alt={name} className="brand-logo" onError={() => setImageFailed(true)} />
      ) : (
        <span className="brand-name">{name}</span>
      )}
    </Link>
  )
}
