import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, type Lab, type Session } from './api'

type SessionContextValue = {
  session: Session | undefined
  loading: boolean
  lab: Lab | undefined
  setLabId: (id: number) => void
  canWrite: boolean
  logout: () => void
}

const SessionContext = createContext<SessionContextValue | null>(null)

const WRITE_ROLES: Lab['role'][] = ['member', 'manager', 'admin']

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const { data: session, isLoading } = useQuery({
    queryKey: ['session'],
    queryFn: () => api<Session>('/api/session/'),
    staleTime: Infinity,
  })
  const [labId, setLabId] = useState<number | null>(null)
  const labs = session?.authenticated ? session.labs : []
  const lab = labs.find((candidate) => candidate.id === labId) ?? labs[0]

  // Paint the page in the workspace's colour. Two workspaces that look identical are how you
  // dose the wrong colony's animals.
  useEffect(() => {
    const colour = lab?.species_info?.colour
    const root = document.documentElement
    if (colour) root.style.setProperty('--accent', colour)
    else root.style.removeProperty('--accent')
    root.dataset.species = lab?.species ?? ''
  }, [lab?.species_info?.colour, lab?.species])

  const logout = useMutation({
    mutationFn: () => api('/api/session/logout/', { method: 'POST' }),
    onSettled: () => queryClient.clear(),
  })

  const value: SessionContextValue = {
    session,
    loading: isLoading,
    lab,
    setLabId,
    // The server enforces roles; hiding buttons just avoids offering actions that would fail.
    canWrite: !!lab && WRITE_ROLES.includes(lab.role),
    logout: () => logout.mutate(),
  }
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext)
  if (!value) throw new Error('useSession must be used inside SessionProvider')
  return value
}
