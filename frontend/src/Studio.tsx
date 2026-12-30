import { AlertTriangle, ArrowLeft, BadgeCheck, CircleHelp, Download, ListVideo, OctagonAlert, Pause, Play, RefreshCw, ScrollText, Sparkles } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { active, api, clock, Job, KINDS, media, Project, Scene, useApp } from './api'
import Inspector from './Inspector'
import Timeline from './Timeline'
import { Dialog, Field, Select, Text } from './ui'

const INTENT = [['sujet', 'Sujet'], ['epoque', 'Époque'], ['lieu', 'Lieu'], ['environnement', 'Environnement'], ['personnages', 'Personnages'], ['vetements', 'Vêtements'], ['objets', 'Objets'], ['meteo', 'Météo'], ['eclairage', 'Éclairage'], ['ambiance', 'Ambiance'], ['emotions', 'Émotions'], ['mouvements', 'Mouvements'], ['camera', 'Caméra'], ['exigences', 'À montrer absolument'], ['choix', 'Sens retenu']] as const
const NATURE: Record<string, string> = { source: 'Fait sourcé', a_verifier: 'À vérifier', reconstitution: 'Reconstitution imaginée', fiction: 'Fiction' }

export default function Studio({ id }: { id: string }) {
  const { status, say, refresh } = useApp()
  const [p, setP] = useState<Project>()
  const [gone, setGone] = useState('')
  const [sel, setSel] = useState('')
  const [view, setView] = useState<'scenario' | 'montage' | 'qualite'>('montage')
  const [time, setTime] = useState(0)
  const [exp, setExp] = useState(false)
  const seen = useRef('')

  const load = useCallback(() => api<Project>(`/api/projects/${id}`).then(setP, e => setGone(e.message)), [id])
  const jobs = useMemo(() => (status?.jobs ?? []).filter(j => j.project_id === id), [status, id])
  const running = jobs.filter(active)
  // Recharge le projet quand une tâche avance ou se termine, pas à chaque seconde.
  const stamp = jobs.map(j => j.id + j.status + (j.status === 'running' ? j.message : '')).join()
  useEffect(() => { if (stamp !== seen.current || !p) { seen.current = stamp; load() } }, [stamp, load, p])
  useEffect(() => { if (p?.doc.scenes.length && !p.doc.scenes.some(s => s.id === sel)) setSel(p.doc.scenes[0].id) }, [p, sel])

  const act = useCallback(async (path: string, method = 'POST', body?: unknown) => {
    try {
      const r = await api<Project | Job>(`/api/projects/${id}${path}`, method, body)
      if ('doc' in r) setP(r); else { await refresh(); load() }
      return true
    } catch (e) { say((e as Error).message, true); load(); return false }
  }, [id, load, refresh, say])

  if (gone) return <div className="page"><p className="empty">{gone}</p><a className="button" href="#">Retour aux projets</a></div>
  if (!p) return <div className="splash">Ouverture du projet…</div>
  const d = p.doc, scenes = d.scenes, i = Math.max(0, scenes.findIndex(s => s.id === sel)), scene = scenes[i]
  const total = p.layout.length ? p.layout[p.layout.length - 1].start + p.layout[p.layout.length - 1].duration : 0
  const incomplete = scenes.filter(s => !s.assets.image && !s.assets.clip).length + scenes.filter(s => (s.narration.trim() || s.dialogue?.length) && s.stale_voice).length
  const main = running.find(j => j.status === 'running') ?? running[0]
  const last = jobs[0]
  const stale = !d.preview || p.updated - d.preview.at > 1.5
  const pick = (sid: string) => { setSel(sid); const l = p.layout.find(x => x.id === sid); if (l) setTime(l.start + .01) }

  return (
    <div className="studio">
      <header className="top">
        <a className="icon" href="#" title="Mes projets"><ArrowLeft size={18} /></a>
        <div className="title"><Text value={d.script.title || p.title} onSave={v => act('', 'PATCH', { script: { title: v } })} /></div>
        {scenes.length > 0 && <div className="tabs slim" role="tablist">
          <button role="tab" aria-selected={view === 'scenario'} onClick={() => setView('scenario')}><ScrollText size={15} />Scénario</button>
          <button role="tab" aria-selected={view === 'montage'} onClick={() => setView('montage')}><ListVideo size={15} />Montage</button>
          {d.quality && <button role="tab" aria-selected={view === 'qualite'} onClick={() => setView('qualite')}><BadgeCheck size={15} />Qualité</button>}
        </div>}
        <div className="spacer" />
        {main ? <div className="now"><progress value={main.progress} /><span>{KINDS[main.kind]} : {main.message}</span><button className="small" onClick={() => api(`/api/jobs/${main.id}/cancel`, 'POST').then(refresh)}>Arrêter</button></div> : scenes.length > 0 && <>
          {incomplete > 0
            ? <button className="primary" onClick={() => act('/run/generate', 'POST', { stop_after_script: false, export: false })}><Sparkles size={16} />Générer ce qui manque</button>
            : <button onClick={() => act('/run/render', 'POST', { draft: true })} disabled={!stale}><RefreshCw size={16} />{stale ? "Mettre à jour l'aperçu" : 'Aperçu à jour'}</button>}
          <button className={incomplete ? '' : 'primary'} disabled={incomplete > 0} title={incomplete ? 'Il manque des images ou des voix' : ''} onClick={() => setExp(true)}>Exporter</button>
        </>}
      </header>

      {!scenes.length ? <Empty main={main} last={last} act={act} prompt={d.brief.prompt || d.brief.source_text} /> : <>
        {d.warnings.length > 0 && <div className="banner"><AlertTriangle size={18} /><div>{d.warnings.map(w => <p key={w}>{w}</p>)}</div><button className="small" onClick={() => act('', 'PATCH', { clear_warnings: true })}>Compris</button></div>}
        {view === 'qualite' && d.quality ? <Report q={d.quality} open={k => { if (scenes[k]) { pick(scenes[k].id); setView('montage') } }} /> : view === 'scenario'
          ? <Script p={p} act={act} open={sid => { pick(sid); setView('montage') }} />
          : <div className="work">
            <Player p={p} scene={scene} time={time} setTime={setTime} setSel={setSel} total={total} />
            <Inspector p={p} scene={scene} index={i} act={act} jobs={running} />
            <Timeline p={p} sel={scene.id} pick={pick} time={time} seek={t => { setTime(t); const l = p.layout.find(x => t >= x.start && t < x.start + x.duration); if (l) setSel(l.id) }} total={total} act={act} />
          </div>}
      </>}
      {exp && <Export p={p} close={() => setExp(false)} act={act} />}
    </div>
  )
}

export type Act = (path: string, method?: string, body?: unknown) => Promise<boolean>

function Empty({ main, last, act, prompt }: { main?: Job; last?: Job; act: Act; prompt: string }) {
  return <div className="center">
    <blockquote>{prompt.slice(0, 400)}</blockquote>
    {main ? <><progress value={main.progress} /><p>{main.message}</p><small className="dim">Tu peux quitter cette page, le travail continue.</small></> : <>
      {last?.error && <p className="err">{last.error}</p>}
      <div className="row"><button className="primary" onClick={() => act('/run/generate', 'POST', { stop_after_script: true, export: false })}><Sparkles size={16} />Écrire le scénario</button><a className="button" href="#moteurs">Voir les moteurs IA</a></div></>}
  </div>
}

const LEVEL: Record<string, [string, typeof BadgeCheck]> = { defaut: ['Défaut', OctagonAlert], attention: ['À regarder', AlertTriangle], inconnu: ['Non vérifié', CircleHelp], ok: ['Bon', BadgeCheck] }

function Report({ q, open }: { q: NonNullable<Project['doc']['quality']>; open: (k: number) => void }) {
  const go = (k: number | null) => k !== null && k !== undefined && <button className="small" onClick={() => open(k)}>Plan {k + 1}</button>
  return <div className="script"><div className="sheet report">
    <div className="score"><b>{String(q.score).replace('.', ',')}</b><span>sur 10</span><p className="dim">Note calculée sur le dernier export. Elle signale des défauts repérables, elle ne remplace pas ton œil.</p></div>
    <h2>Contrôle final</h2>
    <ul>{q.items.map((x, k) => { const [n, Icon] = LEVEL[x.level] ?? LEVEL.inconnu; return <li key={k} className={x.level}><Icon size={17} aria-label={n} /><span><b>{x.area}</b> {x.text}</span>{go(x.scene)}</li> })}</ul>
    {q.fixed.length > 0 && <><h2>Corrigé automatiquement</h2><ul>{q.fixed.map((x, k) => <li key={k}><span>{x.text}</span>{go(x.scene)}</li>)}</ul></>}
  </div></div>
}

function Script({ p, act, open }: { p: Project; act: Act; open: (id: string) => void }) {
  const d = p.doc
  const src = Object.fromEntries(d.sources.map(s => [s.id, s]))
  let chapter = ''
  return <div className="script"><div className="sheet">
    {d.script.synopsis && <p className="synopsis">{d.script.synopsis}</p>}
    {d.script.intent && <details className="intent"><summary>Ce que le logiciel a compris de ta demande</summary><dl>
      {INTENT.map(([k, n]) => { const v = d.script.intent![k]; const t = Array.isArray(v) ? v.join(' ; ') : v; return t ? <div key={k}><dt>{n}</dt><dd>{t}</dd></div> : null })}</dl></details>}
    {d.scenes.map((s, i) => {
      const head = s.chapter && s.chapter !== chapter ? s.chapter : ''
      chapter = s.chapter
      return <div key={s.id}>
        {head && <h2>{head}</h2>}
        <article className="beat">
          <button className="num" title="Ouvrir dans le montage" onClick={() => open(s.id)}>{i + 1}</button>
          <div>
            <Text rows={Math.max(2, Math.ceil(s.narration.length / 78))} value={s.narration} placeholder="Plan sans narration" onSave={v => act(`/scenes/${s.id}`, 'PATCH', { narration: v })} />
            {s.dialogue?.map((l, k) => <p key={k} className="speech"><b>{d.script.characters.find(c => c.id === l.who)?.name ?? '?'}</b> {l.text}</p>)}
            {s.checks.map(c => <p key={c} className="warnline"><AlertTriangle size={14} />{c}</p>)}
            <div className="meta"><span className={`nature ${s.nature}`}>{NATURE[s.nature] ?? s.nature}</span>
              {s.pending.length > 0 && <button className="small" disabled={p.busy} title={s.pending.join(' ')} onClick={() => act('/run/verify', 'POST', { scene: s.id })}>Vérifier le texte modifié</button>}
              {s.sources.map(x => src[x] && <a key={x} href={src[x].url} target="_blank" rel="noreferrer">{src[x].title}</a>)}</div>
            {(s.proofs?.filter(x => s.sentences.includes(x.text)).length ?? 0) > 0 && <details className="proofs"><summary>Voir les preuves</summary>
              {s.proofs!.filter(x => s.sentences.includes(x.text)).map((x, k) => <p key={k}><b>{x.text}</b>{x.detail && <i>Geste imaginé, détail tiré de : </i>}<q>{x.quote}</q>{src[x.source] && <a href={src[x.source].url} target="_blank" rel="noreferrer">{[src[x.source].site, src[x.source].date].filter(Boolean).join(', ') || src[x.source].title}</a>}</p>)}</details>}
          </div>
          <Text rows={3} value={s.visual} placeholder="Ce que l'on voit (l'anglais donne de meilleures images)" onSave={v => act(`/scenes/${s.id}`, 'PATCH', { visual: v })} />
        </article>
      </div>
    })}
  </div></div>
}

function Player({ p, scene, time, setTime, setSel, total }: { p: Project; scene: Scene; time: number; setTime: (t: number) => void; setSel: (id: string) => void; total: number }) {
  const [mode, setMode] = useState<'video' | 'plan'>('video')
  const [on, setOn] = useState(false)
  const ref = useRef<HTMLVideoElement>(null)
  const own = useRef(0)
  const pv = p.doc.preview
  const montage = mode === 'video' && !!pv
  useEffect(() => { const v = ref.current; if (montage && v && Math.abs(time - own.current) > .25) { v.currentTime = Math.min(time, v.duration || time); own.current = time } }, [time, montage])
  useEffect(() => {
    if (!on || !montage) return
    let f = 0
    const tick = () => {
      const v = ref.current
      if (v) { own.current = v.currentTime; setTime(v.currentTime); const l = p.layout.find(x => v.currentTime >= x.start && v.currentTime < x.start + x.duration); if (l) setSel(l.id) }
      f = requestAnimationFrame(tick)
    }
    tick()
    return () => cancelAnimationFrame(f)
  }, [on, montage, p.layout, setTime, setSel])
  const toggle = () => { const v = ref.current; if (v) v.paused ? v.play() : v.pause() }
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.code === 'Space' && !(e.target as HTMLElement).closest('input,textarea,select,button,dialog')) { e.preventDefault(); toggle() } }
    addEventListener('keydown', k)
    return () => removeEventListener('keydown', k)
  }, [])
  const a = scene.assets
  const clip = scene.motion !== 'image' && a.clip ? a.clip : null
  return <section className="player">
    <div className="screen" style={{ '--ar': p.doc.brief.format.replace(':', '/') } as React.CSSProperties}>
      {montage ? <video key={pv!.at} ref={ref} src={`${media(p.id, pv!.file)}?${pv!.at}`} onPlay={() => setOn(true)} onPause={() => setOn(false)} onClick={toggle} onLoadedMetadata={e => { e.currentTarget.currentTime = time }} />
        : clip ? <video key={clip.file} ref={ref} src={media(p.id, clip.file)} controls loop muted />
          : a.image ? <img src={media(p.id, a.image.file)} alt="" /> : <p className="dim">Ce plan n'a pas encore d'image.</p>}
    </div>
    <div className="transport">
      <button className="icon play" aria-label={on ? 'Pause' : 'Lecture'} disabled={!montage} onClick={toggle}>{on ? <Pause size={18} /> : <Play size={18} />}</button>
      <span className="tc">{clock(time)} / {clock(total)}</span>
      <div className="spacer" />
      <div className="tabs slim"><button aria-selected={montage} disabled={!pv} onClick={() => setMode('video')}>Montage</button><button aria-selected={!montage} onClick={() => setMode('plan')}>Plan seul</button></div>
    </div>
  </section>
}

function Export({ p, close, act }: { p: Project; close: () => void; act: Act }) {
  const { options, say } = useApp()
  const fits = options.profiles.filter(x => x.format === p.doc.brief.format)
  const [profile, setProfile] = useState(fits[0].id)
  const [codec, setCodec] = useState('h264')
  const [container, setContainer] = useState('mp4')
  const [subs, setSubs] = useState(p.doc.brief.subtitles)
  const other = options.profiles.filter(x => x.format !== p.doc.brief.format)
  const r = p.doc.render
  return <Dialog title="Exporter la vidéo" close={close}>
    <Field label="Destination" hint={fits.some(x => x.id === profile) ? undefined : "Le format diffère de celui du projet : les bords des images seront recadrés."}>
      <Select value={profile} options={[...fits, ...other]} onChange={v => { setProfile(v); if (subs !== 'aucun') setSubs(options.profiles.find(x => x.id === v)!.subtitles) }} /></Field>
    <div className="two">
      <Field label="Codec"><Select value={codec} options={[{ id: 'h264', name: 'H.264, lu partout' }, { id: 'h265', name: 'H.265, plus léger' }]} onChange={setCodec} /></Field>
      <Field label="Fichier"><Select value={container} options={[{ id: 'mp4', name: 'MP4' }, { id: 'mov', name: 'MOV' }]} onChange={setContainer} /></Field>
    </div>
    <Field label="Sous-titres"><Select value={subs} options={options.subtitles} onChange={setSubs} /></Field>
    <p className="dim">Sans filigrane. Une vidéo réaliste créée par IA doit être signalée comme telle sur TikTok et YouTube au moment de la publier.</p>
    {r && <div className="lastexport"><span>Dernier export : {r.file.split(/[\\/]/).pop()}</span>
      <a className="button small" href={`/api/projects/${p.id}/export`} download><Download size={14} />Enregistrer une copie</a>
      <button className="small" onClick={() => api('/api/open', 'POST', { what: 'exports' }).catch(e => say(e.message, true))}>Ouvrir le dossier</button></div>}
    <div className="row end"><button onClick={close}>Fermer</button><button className="primary" onClick={async () => { if (await act('/run/render', 'POST', { profile, codec, container, subs })) close() }}>Exporter</button></div>
  </Dialog>
}
