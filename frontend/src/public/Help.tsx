// Report a problem. Open to anyone: someone stuck on the sign-in page has no account to report
// with, and a bug nobody can report is a bug nobody fixes.

import { useState } from 'react'
import { api, ApiError } from '../api'

const KINDS = [
  ['bug', 'Something is broken'],
  ['wrong', 'Something is wrong or misleading'],
  ['idea', 'An idea or request'],
  ['other', 'Something else'],
]

export default function Help() {
  const [kind, setKind] = useState('bug')
  const [summary, setSummary] = useState('')
  const [detail, setDetail] = useState('')
  const [page, setPage] = useState('')
  const [replyTo, setReplyTo] = useState('')
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState(false)
  const [error, setError] = useState('')

  async function send(event: React.FormEvent) {
    event.preventDefault()
    if (!summary.trim() || sending) return
    setSending(true)
    setError('')
    try {
      await api('/api/feedback/', {
        method: 'POST',
        body: { kind, summary, detail, page, reply_to: replyTo },
      })
      setSent(true)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That could not be sent. Try again shortly.')
    } finally {
      setSending(false)
    }
  }

  if (sent) {
    return (
      <article className="prose">
        <h1>Thank you</h1>
        <p className="lede">That has been recorded.</p>
        <p>
          If you left a way to reach you, someone will. If you hit another problem, you can{' '}
          <button type="button" className="link" onClick={() => {
            setSent(false); setSummary(''); setDetail(''); setPage(''); setReplyTo('')
          }}>report that one too</button>.
        </p>
      </article>
    )
  }

  return (
    <article className="prose">
      <h1>Report a problem</h1>
      <p className="lede">
        If something is broken, wrong, or just confusing, say so here. You do not need an account,
        and you do not have to tell us who you are.
      </p>

      <form className="report" onSubmit={send}>
        <label>
          What kind of thing is it?
          <select value={kind} onChange={(event) => setKind(event.target.value)}>
            {KINDS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>

        <label>
          In one line, what went wrong? <span className="required">required</span>
          <input value={summary} maxLength={200} required
                 onChange={(event) => setSummary(event.target.value)}
                 placeholder="The Lines tab shows an error instead of an answer" />
        </label>

        <label>
          What did you do, what happened, and what did you expect?
          <textarea value={detail} rows={6} onChange={(event) => setDetail(event.target.value)}
                    placeholder={'I clicked Lines and typed Vil1-cre.\n' +
                                 'It said "pass ?lab=<id> for a lab you belong to".\n' +
                                 'I expected an answer about the line.'} />
          <span className="hint">
            The more exactly you describe what you clicked, the more likely it is to get fixed.
          </span>
        </label>

        <label>
          Where in the app did it happen?
          <input value={page} maxLength={200} onChange={(event) => setPage(event.target.value)}
                 placeholder="Lines, or /studies/4" />
        </label>

        <label>
          How can we reach you? <span className="optional">optional</span>
          <input value={replyTo} maxLength={200} onChange={(event) => setReplyTo(event.target.value)}
                 placeholder="Leave blank to report anonymously" />
          <span className="hint">
            Only filled in if you want an answer. Nothing else about you is recorded.
          </span>
        </label>

        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={!summary.trim() || sending}>
          {sending ? 'Sending…' : 'Send report'}
        </button>
      </form>

      <h2>Before you send</h2>
      <ul>
        <li>
          <strong>Do not paste animal records, personal names or protocol documents</strong> into
          this form. A description of what happened is enough.
        </li>
        <li>
          If you cannot sign in or need access to a lab, that is an account question rather than a
          bug — see <a href="/contact">Contact</a>.
        </li>
      </ul>
    </article>
  )
}
