import { Check as Tick, Play, RefreshCw, Trash2, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { active, api, Job, useApp, Voice } from './api'
import { listen } from './Inspector'
import { Check, Dialog, Field, Pick, Select, Slider } from './ui'

const LIGHT = [{ id: 'homme', name: 'Masculine' }, { id: 'femme', name: 'Féminine' }, { id: 'femme2', name: 'Féminine, plus vive' }]
type Sample = { file: string; engines: string[]; notes: string[]; lines: { doubt: boolean; heard: string }[] }

export default function Voices() {
  const { voices, reloadVoices, status, say, refresh, options } = useApp()
  const [sel, setSel] = useState('homme-documentaire')
  const [dlg, setDlg] = useState<'' | 'design' | 'clone'>('')
  const [text, setText] = useState("Il y a 66 millions d'années, un astéroïde percute la Terre. En quelques heures, tout bascule.")
  const [emotion, setEmotion] = useState('neutre')
  const [style, setStyle] = useState('')
  const [speed, setSpeed] = useState(1)
  const [pitch, setPitch] = useState(0)
  const [take, setTake] = useState(0)
  const [wait, setWait] = useState('')
  const [res, setRes] = useState<Sample | null>(null)
  const v = voices.find(x => x.id === sel) ?? voices[0]
  const jobs = status?.jobs.filter(j => ['voice_candidates', 'voice_sample'].includes(j.kind)) ?? []
  const making = jobs.find(j => active(j) && j.params.voice === v?.id && j.kind === 'voice_candidates')
  const w = jobs.find(j => j.id === wait)
  const stamp = jobs.map(j => j.id + j.status).join()
  const prev = useRef(stamp)
  useEffect(() => { if (prev.current !== stamp) { prev.current = stamp; reloadVoices() } }, [stamp, reloadVoices])
  useEffect(() => {
    if (!w || active(w)) return
    setWait('')
    if (w.status === 'done') api<Sample>('/api/voices/last-sample').then(r => { setRes(r); listen(`/voix/ecoutes/${r.file}`) })
  }, [w])
  const go = (path: string, method = 'POST', body?: unknown) => api<Job>(path, method, body).then(r => { refresh(); reloadVoices(); return r }, e => { say(e.message, true); return null })
  const read = async (n: number) => { setTake(n); setRes(null); const j = await go(`/api/voices/${v.id}/sample`, 'POST', { text, emotion, style, speed, pitch, take: n }); if (j) setWait(j.id) }
  if (!v) return null
  return <div className="page voices">
    <header className="head"><h1>Voix</h1><div className="row"><button onClick={() => setDlg('design')}>Inventer une voix</button><button onClick={() => setDlg('clone')}><Upload size={16} />Cloner une voix</button></div></header>
    <div className="split">
      <ul className="voicelist">{voices.map(x => <li key={x.id}><button aria-pressed={x.id === v.id} onClick={() => { setSel(x.id); setRes(null) }}><b>{x.name}</b><small className="dim">{x.kind === 'fournie' ? 'Fournie' : x.kind === 'clonée' ? 'Clonée avec accord' : 'Créée'}{x.ready ? '' : ', pas encore fixée'}</small></button></li>)}</ul>
      <div className="voicepane">
        <section className="panel">
          <h2>{v.name}</h2>
          {v.consent && <p className="dim">Accord donné par {v.consent.proprietaire}, enregistré le {v.consent.date.slice(0, 10).split('-').reverse().join('/')}.</p>}
          <p className="dim">{v.ready ? "Le timbre est fixé : toutes les phrases reprennent cet enregistrement de référence." : "Le timbre sera fixé au premier essai avec VoxCPM2, puis gardé partout."} C'est une voix de synthèse, pas une personne enregistrée.</p>
          {v.ready && <button className="small" onClick={() => listen(`/voix/${v.id}/reference.wav?${v.version ?? 0}`)}><Play size={14} />Écouter la référence</button>}
          {v.kind !== 'clonée' && <>
            <div className="candidates">{(v.scores ?? []).map((sc, k) => <div key={k} className={v.chosen === k + 1 ? 'on' : ''}>
              <button className="icon" aria-label={`Écouter l'essai ${k + 1}`} onClick={() => listen(`/voix/${v.id}/essai-${k + 1}.wav?${v.version ?? 0}`)}><Play size={16} /></button>
              <span>Essai {k + 1}<small className="dim">{sc < .05 ? 'Très bien compris' : sc < .15 ? 'Bien compris' : 'Mal compris'}</small></span>
              {v.chosen === k + 1 ? <Tick size={16} /> : <button className="small" onClick={() => go(`/api/voices/${v.id}/choose`, 'POST', { n: k + 1 })}>Garder</button>}</div>)}</div>
            <button className="small" disabled={!!making} onClick={() => go(`/api/voices/${v.id}/candidates`)}><RefreshCw size={14} />{making ? making.message : v.scores ? 'Trois nouveaux essais' : 'Faire trois essais'}</button></>}
          {v.kind !== 'fournie' && <button className="small" onClick={() => go(`/api/voices/${v.id}`, 'DELETE')}><Trash2 size={14} />Supprimer cette voix</button>}
        </section>
        <section className="panel">
          <h2>Essayer</h2>
          <textarea rows={3} maxLength={600} value={text} onChange={e => setText(e.target.value)} />
          <div className="two"><Field label="Émotion"><Select value={emotion} options={options.emotions} onChange={setEmotion} /></Field>
            <Field label="Intonation libre"><input value={style} placeholder="slow, almost whispering" onChange={e => setStyle(e.target.value)} /></Field>
            <Slider label="Vitesse" value={speed} min={.7} max={1.4} step={.01} unit="×" onSave={setSpeed} /><Slider label="Ton" value={pitch} min={-4} max={4} step={.5} unit=" demi-tons" onSave={setPitch} /></div>
          <div className="row wrap"><button className="primary" disabled={!!wait || !text.trim()} onClick={() => read(take)}><Play size={16} />{wait ? w?.message ?? 'En attente' : 'Lire'}</button>
            {res && <><button disabled={!!wait} onClick={() => read(take + 1)}>Autre prise</button><button onClick={() => listen(`/voix/ecoutes/${res.file}`)}>Réécouter</button><a className="button" href={`/voix/ecoutes/${res.file}`} download="essai-voix.wav">WAV</a></>}</div>
          {res && <p className="dim">Lu par {res.engines.map(e => ({ voxcpm2: 'VoxCPM2', qwen3: 'Qwen3-TTS', legeres: 'la voix de secours légère, sans émotion ni timbre personnalisé' }[e] ?? e)).join(', ')}.</p>}
          {res?.notes.map(n => <p key={n} className="warnline">{n}</p>)}
          {res?.lines.filter(l => l.doubt).map(l => <p key={l.heard} className="warnline">Prononciation à vérifier. Entendu : « {l.heard} »</p>)}
        </section>
      </div>
    </div>
    {dlg === 'design' && <Design close={() => setDlg('')} done={id => { setDlg(''); setSel(id); reloadVoices(); refresh() }} />}
    {dlg === 'clone' && <Clone close={() => setDlg('')} done={id => { setDlg(''); setSel(id); reloadVoices() }} />}
  </div>
}

function Design({ close, done }: { close: () => void; done: (id: string) => void }) {
  const { say } = useApp()
  const [f, set] = useState({ name: '', description: '', light: 'homme' })
  return <Dialog title="Inventer une voix" close={close}>
    <Field label="Nom"><input autoFocus value={f.name} onChange={e => set({ ...f, name: e.target.value })} /></Field>
    <Field label="Description" hint="Âge, timbre, accent, rythme. L'anglais est mieux compris par VoxCPM2."><textarea rows={3} value={f.description} placeholder="A French woman in her sixties, husky warm voice, slow storyteller" onChange={e => set({ ...f, description: e.target.value })} /></Field>
    <Field label="Voix de secours la plus proche"><Select value={f.light} options={LIGHT} onChange={v => set({ ...f, light: v })} /></Field>
    <div className="row end"><button onClick={close}>Annuler</button><button className="primary" disabled={f.description.trim().length < 8} onClick={() => api<Voice>('/api/voices/design', 'POST', f).then(r => done(r.id), e => say(e.message, true))}>Faire trois essais</button></div>
  </Dialog>
}

function Clone({ close, done }: { close: () => void; done: (id: string) => void }) {
  const { say } = useApp()
  const [f, set] = useState({ name: '', owner: '', transcript: '', light: 'homme' })
  const [ok, setOk] = useState(false)
  const [file, setFile] = useState<File>()
  const [busy, setBusy] = useState(false)
  const send = () => {
    const d = new FormData()
    Object.entries({ ...f, consent: ok ? 'oui' : 'non' }).forEach(([k, v]) => d.append(k, v))
    d.append('file', file!)
    setBusy(true)
    api<Voice>('/api/voices/clone', 'POST', d).then(r => done(r.id), e => { say(e.message, true); setBusy(false) })
  }
  return <Dialog title="Cloner une voix" close={close}>
    <p className="dim">5 à 30 secondes de parole claire, une seule personne, sans musique. L'enregistrement reste sur ton ordinateur.</p>
    <Pick label={<><Upload size={16} />{file ? file.name : "Choisir l'enregistrement"}</>} accept="audio/*" className="" onFile={setFile} />
    <Field label="Nom de la voix"><input value={f.name} onChange={e => set({ ...f, name: e.target.value })} /></Field>
    <Field label="Texte exact prononcé" hint="Facultatif : il sera transcrit automatiquement si le contrôle de voix est installé."><textarea rows={2} value={f.transcript} onChange={e => set({ ...f, transcript: e.target.value })} /></Field>
    <Field label="Propriétaire de la voix"><input value={f.owner} placeholder="Nom et prénom" onChange={e => set({ ...f, owner: e.target.value })} /></Field>
    <Check label="Cette personne m'a donné son accord explicite pour cloner sa voix et utiliser le résultat" value={ok} onChange={setOk} />
    <div className="row end"><button onClick={close}>Annuler</button><button className="primary" disabled={!file || !ok || f.owner.trim().length < 2 || busy} onClick={send}>{busy ? 'Analyse…' : 'Créer la voix'}</button></div>
  </Dialog>
}
