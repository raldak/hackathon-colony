// Sign in. One page of the public site rather than a wall in front of it, so someone who cannot
// get in can still reach Help and Contact from the same screen.

import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, type Session } from '../api'

export default function Login() {
  const queryClient = useQueryClient()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const login = useMutation({
    mutationFn: () => api<Session>('/api/session/login/', { method: 'POST', body: { username, password } }),
    onSuccess: (session) => queryClient.setQueryData(['session'], session),
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    login.mutate()
  }

  return (
    <div className="login">
      <h1>Sign in</h1>
      <p className="muted">
        You need an account and membership of a workspace before any records are visible.
      </p>

      <form onSubmit={submit} className="card stack">
        <label>
          Username
          <input value={username} onChange={(e) => setUsername(e.target.value)}
                 autoComplete="username" required />
        </label>
        <label>
          Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                 autoComplete="current-password" required />
        </label>
        {login.error && <p className="error" role="alert">{login.error.message}</p>}
        <button type="submit" disabled={login.isPending}>
          {login.isPending ? 'Signing in…' : 'Sign in'}
        </button>
      </form>

      <section className="login-help">
        <h2>Trouble signing in?</h2>
        <ul className="plain">
          <li>
            Accounts and workspace access are handled by whoever administers this deployment —
            see <Link to="/contact">Contact</Link>.
          </li>
          <li>
            If the sign-in itself is broken rather than your password,{' '}
            <Link to="/help">report it</Link>. You do not need an account to do that.
          </li>
          <li>
            New here? <Link to="/resources">How to use it</Link> explains what each part does
            before you have anything to look at.
          </li>
        </ul>
      </section>
    </div>
  )
}
