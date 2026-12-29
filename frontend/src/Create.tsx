import { Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, Brief, Project, useApp } from './api'
import { TEMPLATES } from './Home'
import { Check, Field, Select } from './ui'

type Ready = Record<string, { ok: boolean; why: string }>
const DURATIONS = [15, 30, 45, 60, 90, 120, 180, 300, 600, 900]

export default function Create({ preset }: { preset?: string }) {
  const { options, voices, go, say } = useApp()
  const t = TEMPLATES.find(x => x[0] === preset)
  const [b, set] = useState<Brief>({ ...options.brief, ...(t ? { type: t[2], format: t[3], duration: t[4], prompt: t[5], subtitles: t[3] === '9:16' ? 'mobile' : 'classique' } : {}) })
  const [stop, setStop] = useState(true)
  const [busy, setBusy] = useState(false)
  const [ready, setReady] = useState<Ready>()
  useEffect(() => { api<{ ready: Ready }>('/api/engines').then(e => setReady(e.ready)).catch(() => {}) }, [])
  const up = (x: Partial<Brief>) => set({ ...b, ...x })
  const own = b.mode === 'texte'
  const missing = [...new Set([!own && ready && !ready.scenario.ok && ready.scenario.why, ready && !ready.images.ok && ready.images.why, b.quality !== 'rapide' && ready && !ready.video.ok && ready.video.why].filter(Boolean))] as string[]
  const plans = Math.round((own ? b.source_text.split(/\s+/).length / 2.35 : b.duration) / 6.5)
  const videos = { rapide: 0, equilibre: Math.ceil(plans / 3), cinema: plans }[b.quality] ?? 0

  async function start() {
    setBusy(true)
    try {
      const p = await api<Project>('/api/projects', 'POST', b)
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
      {own
        ? <textarea className="big" autoFocus value={b.source_text} onChange={e => up({ source_text: e.target.value })} placeholder={'Colle ta narration ici.\n\nUn titre court sur la première ligne, puis un paragraphe par idée. Le texte est lu tel quel.'} />
        : <textarea className="big" autoFocus value={b.prompt} onChange={e => up({ prompt: e.target.value })} placeholder="Exemple : un documentaire sur la disparition des dinosaures, avec des scènes immersives, une narration masculine et une musique de cinéma." />}
      <div className="cols">
        <section>
          <h2>Contenu</h2>
          <Field label="Type de vidéo"><Select value={b.type} options={options.types} onChange={v => up({ type: v })} /></Field>
          {!own && <Field label="Durée"><select value={b.duration} onChange={e => up({ duration: +e.target.value })}>{DURATIONS.map(d => <option key={d} value={d}>{d < 60 ? `${d} secondes` : d % 60 ? `${Math.floor(d / 60)} min ${d % 60}` : `${d / 60} minute${d > 60 ? 's' : ''}`}</option>)}</select></Field>}
          <Field label="Style visuel"><Select value={b.style} options={options.styles} onChange={v => up({ style: v })} /></Field>
          {!own && <Check label="Vérifier les faits sur Wikipédia" hint="Pour les documentaires et vidéos éducatives" value={b.research} onChange={v => up({ research: v })} />}
        </section>
        <section>
          <h2>Voix et son</h2>
          <Field label="Voix"><Select value={b.voice} options={voices} onChange={v => up({ voice: v })} /></Field>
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
      {missing.length > 0 && <div className="banner"><div>{missing.map(m => <p key={m}>{m}</p>)}</div><a className="button" href="#moteurs">Installer</a></div>}
      <footer className="launch">
        <div><Check label="M'arrêter après le scénario pour que je le relise" value={stop} onChange={setStop} />
          <small className="dim">Environ {plans} plans{videos ? `, dont ${videos} en vidéo IA. Compte autour de ${Math.round(videos * 5 * 1.3)} minutes de calcul vidéo sur une RTX 3060, d'après un test publié` : ', animés par des mouvements de caméra'}.</small></div>
        <button className="primary large" disabled={busy || !(own ? b.source_text : b.prompt).trim()} onClick={start}><Sparkles size={18} />Générer</button>
      </footer>
    </div>
  )
}
