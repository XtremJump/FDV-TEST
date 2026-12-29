import { Check, Play, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { active, api, useApp, Voice } from './api'
import { Dialog } from './ui'

const GROUPS = [['', 'Toutes'], ['homme', 'Masculines'], ['femme', 'Féminines'], ['perso', 'Mes voix']] as const
type Props = { label: string; value: string; onChange: (id: string) => void; empty?: string }

/** Bouton qui ouvre la liste des voix ; chaque voix lit le même texte, pour les comparer à l'oreille. */
export function VoicePicker({ label, value, onChange, empty }: Props) {
  const { voices } = useApp()
  const [open, setOpen] = useState(false)
  const name = value ? voices.find(v => v.id === value)?.name ?? 'Voix supprimée' : empty
  return <div className="field"><span>{label}</span>
    <button type="button" className="pickvoice" aria-haspopup="dialog" aria-label={`${label} : ${name}. Changer`} onClick={() => setOpen(true)}><span>{name}</span><small className="dim">Changer</small></button>
    {open && <Chooser {...{ label, value, empty }} close={() => setOpen(false)} onChange={v => { onChange(v); setOpen(false) }} />}</div>
}

function Chooser({ value, onChange, empty, close }: Props & { close: () => void }) {
  const { voices, status, refresh, reloadVoices, say } = useApp()
  const [group, setGroup] = useState('')
  const [on, setOn] = useState('')
  const audio = useRef<HTMLAudioElement | null>(null)
  const job = status?.jobs.find(j => active(j) && ['voice_prepare', 'voice_candidates'].includes(j.kind))
  const step = job ? job.id + job.message : ''
  useEffect(() => { reloadVoices() }, [step, reloadVoices])
  useEffect(() => () => audio.current?.pause(), [])
  const list = voices.filter(v => !group || (group === 'perso' ? v.kind !== 'fournie' : v.gender === group))
  const missing = voices.filter(v => !v.ready).length
  const play = (v: Voice) => {
    audio.current?.pause()
    if (on === v.id) return setOn('')
    const a = audio.current = new Audio(`/voix/${v.id}/reference.wav?${v.version ?? 0}`)
    a.onended = () => setOn('')
    setOn(v.id)
    a.play().catch(() => { setOn(''); say("Cet extrait n'a pas pu être lu.", true) })
  }
  const prepare = (voice?: string) => api('/api/voices/prepare', 'POST', { voice }).then(refresh, e => say(e.message, true))
  return <Dialog title="Choisir une voix" close={close} wide>
    <div className="tabs slim" role="group" aria-label="Filtrer les voix">{GROUPS.map(([k, n]) => <button key={k} aria-pressed={group === k} onClick={() => setGroup(k)}>{n}</button>)}</div>
    {empty && <button className={value ? '' : 'chosen'} aria-pressed={!value} onClick={() => onChange('')}>{empty}</button>}
    <ul className="voicecards">{list.map(v => <li key={v.id} className={v.id === value ? 'on' : ''}>
      {v.ready
        ? <button className="icon" aria-label={`${on === v.id ? 'Arrêter' : 'Écouter'} ${v.name}`} onClick={() => play(v)}>{on === v.id ? <Square size={18} /> : <Play size={18} />}</button>
        : <button className="icon" disabled={!!job} aria-label={`Créer l'extrait de ${v.name}`} title="Créer l'extrait" onClick={() => prepare(v.id)}><Play size={18} opacity={.4} /></button>}
      <button className="name" aria-pressed={v.id === value} onClick={() => onChange(v.id)}><b>{v.name}</b><small className="dim">{v.ready ? v.kind === 'fournie' ? 'Extrait prêt' : v.kind === 'clonée' ? 'Clonée avec accord' : 'Créée par toi' : 'Extrait à créer'}</small></button>
      {v.id === value && <Check size={18} aria-label="Voix choisie" />}</li>)}</ul>
    {!list.length && <p className="dim">Tu n'as pas encore de voix à toi. La page Voix permet d'en inventer une ou d'en cloner une avec accord.</p>}
    {job ? <div className="making" role="status"><span>{job.message}</span><progress value={job.progress} /></div>
      : missing > 0 && <div className="row wrap"><button onClick={() => prepare()}>Créer {missing > 1 ? `les ${missing} extraits manquants` : "l'extrait manquant"}</button><small className="dim">À faire une seule fois. Le calcul se fait sur ta carte graphique.</small></div>}
    <div className="row end"><button onClick={close}>Fermer</button></div>
  </Dialog>
}
