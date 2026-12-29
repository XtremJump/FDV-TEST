import { Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, Brief, LibItem, Project, useApp } from './api'
import { TEMPLATES } from './Home'
import { Check, Field, Select } from './ui'
import { VoicePicker } from './VoicePicker'

type Ready = Record<string, { ok: boolean; why: string }>
const TRIES: Record<string, number> = { rapide: 1, equilibre: 2, cinema: 3, ultra: 4 }
const long = (d: number) => d < 60 ? `${d} secondes` : d % 60 ? `${Math.floor(d / 60)} min ${d % 60}` : `${d / 60} minute${d > 60 ? 's' : ''}`
const DURATIONS = [15, 30, 45, 60, 90, 120, 180, 300, 600, 900]

export default function Create({ preset }: { preset?: string }) {
  const { options, voices, go, say } = useApp()
  const t = TEMPLATES.find(x => x[0] === preset)
  const [base, set] = useState<Brief>({ ...options.brief, ...(t ? { type: t[2], format: t[3], duration: t[4], prompt: t[5], subtitles: t[3] === '9:16' ? 'mobile' : 'classique' } : {}) })
  const [stop, setStop] = useState(true)
  const [busy, setBusy] = useState(false)
  const [ready, setReady] = useState<Ready>()
  useEffect(() => { api<{ ready: Ready }>('/api/engines').then(e => setReady(e.ready)).catch(() => {}) }, [])
  // Ce que la demande dit en toutes lettres règle les options, sauf celles que l'utilisateur a choisies lui-même.
  const [found, setFound] = useState<Partial<Brief>>({})
  const [mine, setMine] = useState<string[]>([])
  const [lib, setLib] = useState<LibItem[]>([])
  const [use, setUse] = useState<string[]>([])
  useEffect(() => { api<LibItem[]>('/api/library').then(setLib).catch(() => {}) }, [])
  useEffect(() => { const t = setTimeout(() => api<Partial<Brief>>('/api/understand', 'POST', { prompt: base.prompt }).then(setFound).catch(() => {}), 350); return () => clearTimeout(t) }, [base.prompt])
  const read = Object.fromEntries(Object.entries(base.mode === 'texte' ? {} : found).filter(([k]) => !mine.includes(k))) as Partial<Brief>
  const b: Brief = { ...base, ...read, ...(read.format && !mine.includes('subtitles') && !read.subtitles && base.subtitles !== 'aucun' ? { subtitles: read.format === '9:16' || read.format === '4:5' ? 'mobile' : 'classique' } : {}) }
  const up = (x: Partial<Brief>) => { set({ ...base, ...x }); setMine([...new Set([...mine, ...Object.keys(x).filter(k => k !== 'prompt')])]) }
  const own = b.mode === 'texte'
  // Le mode choisi passe avant le type : une actualité ne s'invente pas, un conte n'est pas présenté comme vrai.
  const truth = b.truth || (options.types.find(x => x.id === b.type)?.factual ? 'vrai' : 'invente')
  const fits = options.types.filter(x => own || (truth === 'vrai' ? !x.never_true : !x.factual))
  const type = fits.some(x => x.id === b.type) ? b.type : truth === 'vrai' ? 'documentaire-histoire' : 'histoire'
  const label = (list: { id: string; name: string }[], id?: string) => list.find(x => x.id === id)?.name.toLowerCase()
  const heard = [read.duration && long(read.duration), label(options.types, read.type), label(voices, read.voice) && `voix : ${label(voices, read.voice)}`, label(options.styles, read.style), read.format && `format ${read.format}`, read.music === 'aucune' && 'sans musique', read.subtitles === 'aucun' && 'sans sous-titres'].filter(Boolean)
  const missing = [...new Set([!own && ready && !ready.scenario.ok && ready.scenario.why, ready && !ready.images.ok && ready.images.why, b.quality !== 'rapide' && ready && !ready.video.ok && ready.video.why].filter(Boolean))] as string[]
  const plans = Math.round((own ? b.source_text.split(/\s+/).length / 2.35 : b.duration) / (['cinema', 'ultra'].includes(b.quality) ? 5 : 6.5))
  const videos = { rapide: 0, equilibre: Math.ceil(plans / 3), cinema: plans, ultra: plans }[b.quality] ?? 0
  const hours = (plans * (TRIES[b.quality] ?? 1) * .4 + videos * 7) / 60

  async function start() {
    setBusy(true)
    try {
      const p = await api<Project>('/api/projects', 'POST', { ...b, type, truth: own ? '' : truth, library: use })
      await api(`/api/projects/${p.id}/run/generate`, 'POST', { stop_after_script: stop, export: false })
      go(`projet/${p.id}`)
    } catch (e) { say((e as Error).message, true); setBusy(false) }
  }
  return (
    <div className="page create">
      <h1>Nouvelle vidéo</h1>
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={!own} onClick={() => up({ mode: 'ia' })}>Décrire une idée</button>
        <button role="tab" aria-selected={own} onClick={() => up({ mode: 'texte' })}>J'ai déjà mon texte</button>
      </div>
      {!own && <div className="truths" role="radiogroup" aria-label="Vrai ou inventé">
        {([['vrai', 'Histoire vraie', "Il cherche d'abord des sources, puis chaque phrase est prouvée. Histoire, actualité, science ou autre."],
          ['invente', 'Histoire inventée', "Il imagine tout, puis relit pour que rien ne se contredise, du début à la fin."]] as const).map(([k, n, note]) =>
          <button key={k} role="radio" aria-checked={truth === k} onClick={() => up({ truth: k })}><b>{n}</b><small>{note}</small></button>)}</div>}
      {own
        ? <textarea className="big" autoFocus value={b.source_text} onChange={e => up({ source_text: e.target.value })} placeholder={'Colle ta narration ici.\n\nUn titre court sur la première ligne, puis un paragraphe par idée. Le texte est lu tel quel.'} />
        : <textarea className="big" autoFocus value={b.prompt} onChange={e => up({ prompt: e.target.value })} placeholder={truth === 'vrai' ? "Exemple : la vraie histoire du naufrage du Titanic, avec des scènes immersives et une musique de cinéma." : "Exemple : une gardienne de phare découvre que la lumière répond à ses questions. Fin inattendue."} />}
      {!own && heard.length > 0 && <p className="heard"><b>Compris dans ta demande :</b> {heard.join(', ')}.</p>}
      {!own && truth === 'vrai' && <Field label="Tes liens (facultatif)" hint="Colle des adresses d'articles à utiliser en priorité, une par ligne. Sans lien, il cherche dans Wikipédia, la presse en accès libre et les articles scientifiques."><textarea rows={2} value={b.links} placeholder="https://" onChange={e => up({ links: e.target.value })} /></Field>}
      <div className="cols">
        <section>
          <h2>Contenu</h2>
          <Field label="Type de vidéo"><Select value={type} options={fits} onChange={v => up({ type: v })} /></Field>
          {!own && <Field label="Durée"><select value={b.duration} onChange={e => up({ duration: +e.target.value })}>{[...new Set([...DURATIONS, b.duration])].sort((x, y) => x - y).map(d => <option key={d} value={d}>{long(d)}</option>)}</select></Field>}
          <Field label="Style visuel"><Select value={b.style} options={options.styles} onChange={v => up({ style: v })} /></Field>
        </section>
        <section>
          <h2>Voix et son</h2>
          <VoicePicker label="Voix" value={b.voice} onChange={v => up({ voice: v })} />
          <Field label="Musique"><Select value={b.music} options={[{ id: 'ia', name: 'Composée par IA' }, { id: 'nappe', name: 'Nappe simple, sans IA' }, { id: 'aucune', name: 'Aucune' }]} onChange={v => up({ music: v })} /></Field>
          <Field label="Sous-titres"><Select value={b.subtitles} options={options.subtitles} onChange={v => up({ subtitles: v })} /></Field>
        </section>
        <section>
          <h2>Image</h2>
          <div className="formats" role="radiogroup" aria-label="Format">
            {options.formats.map(f => { const [w, h] = f.split(':').map(Number); const k = 30 / Math.max(w, h)
              return <button key={f} role="radio" aria-checked={b.format === f} onClick={() => up({ format: f, subtitles: b.subtitles === 'aucun' ? 'aucun' : h > w ? 'mobile' : 'classique' })}><i style={{ width: w * k, height: h * k }} />{f}</button> })}
          </div>
          <div className="qualities" role="radiogroup" aria-label="Qualité">
            {options.qualities.map(q => <button key={q.id} role="radio" aria-checked={b.quality === q.id} onClick={() => up({ quality: q.id })}><b>{q.name}</b><small>{q.note}</small></button>)}
          </div>
        </section>
      </div>
      {lib.length > 0 && !own && <section className="reuse"><h2>Reprendre de ma bibliothèque</h2><div className="row wrap">{lib.map(x => <button key={x.id} className="small chip" aria-pressed={use.includes(x.id)} onClick={() => setUse(use.includes(x.id) ? use.filter(y => y !== x.id) : [...use, x.id])}>
        {x.image && <img src={`/bibliotheque/${x.image}`} alt="" />}{x.name}</button>)}</div></section>}
      {missing.length > 0 && <div className="banner"><div>{missing.map(m => <p key={m}>{m}</p>)}</div><a className="button" href="#moteurs">Installer</a></div>}
      <footer className="launch">
        <div><Check label="M'arrêter après le scénario pour que je le relise" value={stop} onChange={setStop} />
          <small className="dim">Environ {plans} plans{videos ? `, dont ${videos} en vidéo IA. Au moins ${hours < 1 ? `${Math.max(5, Math.round(hours * 12) * 5)} minutes` : `${Math.round(hours)} h`} de calcul sur une RTX 3060 12 Go, sans compter la finition et les plans refaits` : ', animés par des mouvements de caméra'}.</small></div>
        <button className="primary large" disabled={busy || !(own ? b.source_text : b.prompt).trim()} onClick={start}><Sparkles size={18} />Générer</button>
      </footer>
    </div>
  )
}
