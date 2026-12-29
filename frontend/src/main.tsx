import '@fontsource-variable/instrument-sans'
import './styles.css'
import { AudioLines, Clapperboard, Cpu, House, Settings as Gear, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { active, api, Ctx, Job, KINDS, Options, Status, useApp, Voice } from './api'
import Create from './Create'
import Engines from './Engines'
import Home from './Home'
import Settings from './Settings'
import Studio from './Studio'
import Voices from './Voices'

const NAV = [['', 'Accueil', House], ['creer', 'Créer', Clapperboard], ['voix', 'Voix', AudioLines], ['moteurs', 'Moteurs IA', Cpu], ['reglages', 'Réglages', Gear]] as const

function App() {
  const [hash, setHash] = useState(location.hash.slice(1))
  const [options, setOptions] = useState<Options>()
  const [status, setStatus] = useState<Status | null>(null)
  const [voices, setVoices] = useState<Voice[]>([])
  const [toast, setToast] = useState<{ m: string; bad?: boolean } | null>(null)
  const [down, setDown] = useState(false)
  const [panel, setPanel] = useState(false)
  const known = useRef<Record<string, string> | null>(null)

  const say = useCallback((m: string, bad?: boolean) => setToast({ m, bad }), [])
  const go = useCallback((h: string) => { location.hash = h }, [])
  const refresh = useCallback(async () => {
    try {
      const s = await api<Status>('/api/status')
      setStatus(s)
      setDown(false)
      const prev = known.current
      if (prev) for (const j of s.jobs) if (j.status === 'failed' && prev[j.id] !== 'failed') say(`${KINDS[j.kind] ?? j.kind} : ${j.error}`, true)
      known.current = Object.fromEntries(s.jobs.map(j => [j.id, j.status]))
    } catch { setDown(true) }
  }, [say])
  const reloadVoices = useCallback(() => { api<Voice[]>('/api/voices').then(setVoices).catch(() => {}) }, [])

  useEffect(() => {
    const f = () => setHash(location.hash.slice(1))
    addEventListener('hashchange', f)
    const load = () => api<Options>('/api/options').then(setOptions).catch(() => setTimeout(load, 1500))
    load(); reloadVoices(); refresh()
    const t = setInterval(refresh, 1200)
    return () => { removeEventListener('hashchange', f); clearInterval(t) }
  }, [refresh, reloadVoices])
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), toast.bad ? 12000 : 4500); return () => clearTimeout(t) } }, [toast])

  if (!options) return <div className="splash">Ouverture de FDV Studio…</div>
  const [page, arg] = hash.split('/')
  const running = status?.jobs.filter(active) ?? []
  const main = running.find(j => j.status === 'running') ?? running[0]
  return (
    <Ctx.Provider value={{ options, status, voices, reloadVoices, refresh, say, go }}>
      <div className="app">
        <nav className="rail">
          <div className="brand" aria-hidden>F</div>
          {NAV.map(([id, name, Icon]) => (
            <a key={id} href={`#${id}`} className={page === id || (id === '' && page === 'projet') ? 'on' : ''}><Icon size={20} strokeWidth={1.7} /><span>{name}</span></a>
          ))}
          <button className={`railjob ${main ? 'busy' : ''}`} onClick={() => setPanel(!panel)} title="Tâches">
            <Ring v={main?.progress ?? 0} on={!!main} /><span>{main ? `${Math.round(main.progress * 100)} %` : 'Tâches'}</span>
          </button>
        </nav>
        <main>
          {down && <div className="banner bad">Le moteur du logiciel ne répond plus. Relance FDV Studio ; ton travail est enregistré.</div>}
          {page === '' && <Home />}
          {page === 'creer' && <Create key={arg} preset={arg} />}
          {page === 'projet' && arg && <Studio key={arg} id={arg} />}
          {page === 'voix' && <Voices />}
          {page === 'moteurs' && <Engines />}
          {page === 'reglages' && <Settings />}
        </main>
        {panel && <JobsPanel jobs={status?.jobs ?? []} close={() => setPanel(false)} />}
        {toast && <div className={`toast ${toast.bad ? 'bad' : ''}`} role="status"><span>{toast.m}</span><button className="icon" aria-label="Fermer" onClick={() => setToast(null)}><X size={16} /></button></div>}
      </div>
    </Ctx.Provider>
  )
}

const Ring = ({ v, on }: { v: number; on: boolean }) => (
  <svg width="26" height="26" viewBox="0 0 26 26"><circle cx="13" cy="13" r="10" fill="none" stroke="var(--line)" strokeWidth="3" />
    {on && <circle cx="13" cy="13" r="10" fill="none" stroke="var(--accent)" strokeWidth="3" strokeLinecap="round" strokeDasharray={`${Math.max(.03, v) * 62.8} 62.8`} transform="rotate(-90 13 13)" />}</svg>
)

const STATE: Record<string, string> = { queued: 'En attente', running: 'En cours', done: 'Terminée', failed: 'Échec', cancelled: 'Annulée', interrupted: 'Interrompue' }

function JobsPanel({ jobs, close }: { jobs: Job[]; close: () => void }) {
  const { refresh, say } = useApp()
  const act = (j: Job, what: string) => api(`/api/jobs/${j.id}/${what}`, 'POST').then(refresh, e => say(e.message, true))
  return (
    <aside className="jobs">
      <header><h2>Tâches</h2><button className="icon" aria-label="Fermer" onClick={close}><X size={18} /></button></header>
      {!jobs.length && <p className="dim">Aucune tâche pour le moment.</p>}
      {jobs.map(j => (
        <div key={j.id} className={`job ${j.status}`}>
          <div className="row"><b>{KINDS[j.kind] ?? j.kind}</b><span className="dim">{STATE[j.status]}</span></div>
          {active(j) && <><progress value={j.progress} /><small>{j.message}</small></>}
          {j.error && <small className="err">{j.error}</small>}
          <div className="row end">
            {active(j) && <button className="small" onClick={() => act(j, 'cancel')}>Arrêter</button>}
            {['failed', 'cancelled', 'interrupted'].includes(j.status) && <button className="small" onClick={() => act(j, 'retry')}>{j.status === 'failed' ? 'Relancer' : 'Reprendre'}</button>}
          </div>
        </div>
      ))}
    </aside>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
