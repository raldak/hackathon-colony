// Contact. Every address here comes from this deployment's configuration — nothing is invented in
// the code, so an unset field says it is unset rather than pointing someone at a made-up inbox.

import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type SiteInfo } from '../api'

export default function Contact() {
  const [site, setSite] = useState<SiteInfo | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    api<SiteInfo>('/api/site-info/').then(setSite).catch(() => setFailed(true))
  }, [])

  return (
    <article className="prose">
      <h1>Contact</h1>
      <p className="lede">Who to ask, depending on what you need.</p>

      <h2>Something is broken</h2>
      <p>
        Report it on the <Link to="/help">Help</Link> page. No account needed, and you can report
        anonymously.
      </p>

      <h2>You cannot sign in, or you need access to a lab</h2>
      <p>
        Accounts, seats and lab membership are handled by whoever administers this deployment.
        {site?.it_help ? (
          <> At this institution that is{' '}
            <a href={`mailto:${site.it_help}`}>{site.it_help}</a>.</>
        ) : (
          <> No administrator contact has been configured for this deployment yet.</>
        )}
      </p>

      <h2>Questions about the work itself</h2>
      {site?.contact_email ? (
        <p>
          {site.contact_name && <>{site.contact_name} — </>}
          <a href={`mailto:${site.contact_email}`}>{site.contact_email}</a>
          {site.institution && <>, {site.institution}</>}
        </p>
      ) : (
        <p className="muted">
          No contact has been set for this deployment yet. Whoever runs it can set
          <code> COLONY_SITE_CONTACT_NAME</code> and <code>COLONY_SITE_CONTACT_EMAIL</code>, and
          this page will show them.
        </p>
      )}

      {site?.ai_policy_url && (
        <>
          <h2>Questions about using AI with your data</h2>
          <p>
            The Lines, Strains and PK screens send what you type to an AI service and to public
            databases. What you may use them for is set by your institution&rsquo;s policy:{' '}
            <a href={site.ai_policy_url} target="_blank" rel="noreferrer">AI use policy</a>.
          </p>
        </>
      )}

      <h2>Animal welfare, protocols and husbandry policy</h2>
      <p>
        This app does not answer those, and nobody should take an answer from it. Counting rules
        for protocol limits, weaning exceptions, breeder retirement and anything else your IACUC
        decides go to your institution&rsquo;s animal care office and your protocol&rsquo;s PI.
      </p>

      {failed && (
        <p className="muted">
          Contact details could not be loaded just now. The Help page still works.
        </p>
      )}
    </article>
  )
}
