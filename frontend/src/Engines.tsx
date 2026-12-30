import { ExternalLink, Play } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { active, api, Hardware, Job, size, useApp } from './api'
import { listen } from './Inspector'
import { Dialog } from './ui'

type Comp = { id: string; name: string; role: string; license: string; size: number; essential: boolean; installed: boolean }
type Pack = Comp & { group: string; commercial: string; vram: string; note: string; page: string; missing: number }
type Bench = { voix: string; date: string; appareil: string; carte: string | null; erreurs: number; identite_min: number; rtf: number; vram_mb: number | null; lecture: string; valide: boolean; seuils: string; textes: { texte: string; erreurs: number; entendu: string; fichier: string }[] }
type State = { components: Comp[]; packs: Pack[]; models_dir: string; bench: Record<string, Bench>; tasks: Task[]; card: { name: string; vram_total: number; remote: boolean } | null; voice_engines: { id: string; name: string; ok: boolean; why: string }[] }
type Task = { id: string; name: string; setting: string; chosen: string; used: string | null; auto: boolean; engines: { id: string; value: string; name: string; note: string; ok: boolean; why: string; fits: boolean; too_big: string; where: string }[] }
type Gen = { id: number; title: string | null; kind: string; engine: string; seconds: number; vram_mb: number | null; created: number }

export default function Engines() {
  const { status, say, refresh } = useApp()
  const [s, setS] = useState<State>()
  const [hist, setHist] = useState<Gen[]>([])
  const [del, setDel] = useState<Pack | null>(null)
  const load = useCallback(() => { api<State>('/api/engines').then(setS, e => say(e.message, true)); api<Gen[]>('/api/history').then(setHist, () => {}) }, [say])
  const stamp = status?.jobs.map(j => j.id + j.status).join() ?? ''
  const prev = useRef('')
  useEffect(() => { if (prev.current !== stamp || !s) { prev.current = stamp; load() } }, [stamp, load, s])
  if (!s) return <div className="splash">Lecture des moteurs…</div>
  const job = (kind: string, key: string, id: string) => status?.jobs.find(j => j.kind === kind && j.params[key] === id && active(j))
  const go = (path: string, method = 'POST', body?: unknown) => api(path, method, body).then(() => { refresh(); load() }, e => say(e.message, true))
  const todo = [...s.components.filter(c => c.essential && !c.installed), ...s.packs.filter(c => c.essential && !c.installed)]
  const all = async () => {
    for (const c of s.components) if (c.essential && !c.installed) await go(`/api/install/${c.id}`)
    for (const c of s.packs) if (c.essential && !c.installed) await go(`/api/download/${c.id}`)
  }
  const pending = status?.jobs.some(j => active(j) && ['install', 'download'].includes(j.kind))
  const need = todo.reduce((n, c) => n + ('missing' in c && (c as Pack).missing ? (c as Pack).missing : c.size), 0)
  return <div className="page engines">
    <h1>Moteurs IA</h1>
    {status && <Gauges h={status.hardware} />}
    {todo.length > 0 && <div className="setup"><div><b>Il manque {todo.length} éléments essentiels</b><p>Environ {size(need)} à télécharger. Tout est gratuit, et le téléchargement reprend s'il est coupé.</p></div>
      <button className="primary large" disabled={pending} onClick={all}>{pending ? 'Installation en cours' : 'Tout installer'}</button></div>}
    <h2 className="sec">Quel moteur pour quelle tâche</h2>
    <p className="dim">{s.card ? `Images et vidéos calculées par ${s.card.remote ? 'la carte louée' : 'ta carte'} : ${s.card.name}, ${Math.round(s.card.vram_total / 1024)} Go.` : 'Aucune carte graphique utilisable pour le moment.'}</p>
    <div className="tasks">{s.tasks.map(t => { const now = t.engines.find(e => e.id === t.used), want = t.engines.find(e => e.value === t.chosen) ?? t.engines[0]
      return <div key={t.id} className="task"><b>{t.name}</b>
        {t.setting ? <select aria-label={`Moteur : ${t.name}`} value={t.chosen} onChange={e => go('/api/settings', 'PUT', { [t.setting]: e.target.value })}>{t.auto && <option value="auto">Le meilleur disponible</option>}
          {t.engines.map(e => <option key={e.id} value={e.value} disabled={!e.fits}>{e.name}{e.fits ? e.ok ? '' : ' (pas installé)' : ' (carte trop petite)'}</option>)}</select> : <span>{want.name}</span>}
        <span className={`tag ${now ? 'ok' : 'wait'}`}>{now ? 'Prêt' : 'Indisponible'}</span>
        <small className="dim">{now ? `${now.name}, sur ${now.where}` : want.why}</small></div> })}</div>
    <h2 className="sec">Logiciels</h2>
    <div className="list">{s.components.map(c => <Row key={c.id} c={c} job={job('install', 'component', c.id)} start={() => go(`/api/install/${c.id}`)} verb="Installer" />)}</div>
    {[...new Set(s.packs.map(x => x.group))].map(g => <section key={g}><h2 className="sec">{g}</h2>
      <div className="list">{s.packs.filter(x => x.group === g).map(c => <Row key={c.id} c={c} job={job('download', 'pack', c.id)} start={() => go(`/api/download/${c.id}`)} verb="Télécharger" remove={() => setDel(c)} />)}</div></section>)}
    <h2 className="sec">Mesure des voix sur cet ordinateur</h2>
    <p className="dim">Cinq textes documentaires sont lus, puis réécoutés par un moteur de transcription. Un moteur est validé sur des mesures faites ici, jamais sur les chiffres de l'éditeur.</p>
    <div className="list">{s.voice_engines.map(e => { const b = s.bench[e.id], j = job('voice_bench', 'engine', e.id)
      return <div key={e.id} className="item bench"><div className="grow"><b>{e.name}</b> <span className={`tag ${b?.valide ? 'ok' : 'wait'}`}>{b ? b.valide ? 'Validé' : 'Mesuré, sous le seuil' : 'Non validé'}</span>
        {!e.ok && <p className="dim">{e.why}</p>}
        {b && <><p>{(b.erreurs * 100).toFixed(1).replace('.', ',')} % de mots mal compris, ressemblance minimale {String(b.identite_min).replace('.', ',')}, {(1 / b.rtf).toFixed(1).replace('.', ',')} s de voix par seconde de calcul{b.vram_mb ? `, ${size(b.vram_mb * 1048576)} de mémoire graphique` : ''}.</p>
          <p className="dim">Mesuré le {b.date} sur {b.appareil === 'cpu' ? 'le processeur' : b.carte ?? b.appareil}. Seuils : {b.seuils}.</p>
          <div className="row wrap">{b.textes.map(t => <button key={t.texte} className="small" title={`Entendu : ${t.entendu}`} onClick={() => listen(`/api/bench/${t.fichier}`)}><Play size={13} />{t.texte}</button>)}</div></>}
        {j && <Prog j={j} />}</div>
        <button className="small" disabled={!e.ok || !!j} onClick={() => go('/api/bench', 'POST', { engine: e.id })}>{b ? 'Mesurer à nouveau' : 'Mesurer'}</button></div> })}</div>
    <h2 className="sec">Historique des générations</h2>
    {hist.length ? <div className="tablewrap"><table><thead><tr><th>Date</th><th>Projet</th><th>Travail</th><th>Moteur</th><th className="n">Durée</th><th className="n">Mémoire GPU</th></tr></thead>
      <tbody>{hist.map(h => <tr key={h.id}><td>{new Date(h.created * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}</td><td>{h.title ?? 'Projet supprimé'}</td><td>{h.kind}</td><td>{h.engine}</td><td className="n">{h.seconds < 90 ? `${Math.round(h.seconds)} s` : `${Math.round(h.seconds / 60)} min`}</td><td className="n">{h.vram_mb ? size(h.vram_mb * 1048576) : 'aucune'}</td></tr>)}</tbody></table></div>
      : <p className="dim">Rien n'a encore été généré.</p>}
    {del && <Dialog title={`Supprimer ${del.name} ?`} close={() => setDel(null)}><p>{size(del.size)} seront libérés. Tu pourras le retélécharger.</p>
      <div className="row end"><button onClick={() => setDel(null)}>Garder</button><button className="danger" onClick={() => { go(`/api/download/${del.id}`, 'DELETE'); setDel(null) }}>Supprimer</button></div></Dialog>}
  </div>
}

const Prog = ({ j }: { j: Job }) => <div className="prog"><progress value={j.progress} /><small>{j.status === 'queued' ? 'En attente' : j.message}</small></div>

function Row({ c, job, start, verb, remove }: { c: Comp | Pack; job?: Job; start: () => void; verb: string; remove?: () => void }) {
  const { refresh } = useApp()
  const p = 'group' in c ? c : null
  return <div className="item"><div className="grow"><b>{c.name}</b> {c.installed ? <span className="tag ok">Installé</span> : !c.essential && <span className="tag">Facultatif</span>}
    <p>{c.role}</p><p className="dim">Licence {c.license}{p && `, usage commercial : ${p.commercial}. Mémoire graphique : ${p.vram}`}. {p?.note}</p>
    {job && <Prog j={job} />}</div>
    {p && <a className="icon" href={p.page} target="_blank" rel="noreferrer" title="Page officielle"><ExternalLink size={16} /></a>}
    <span className="n dim">{size(c.size)}</span>
    {job ? <button className="small" onClick={() => api(`/api/jobs/${job.id}/cancel`, 'POST').then(refresh)}>Arrêter</button> : !c.installed ? <button className="small" onClick={start}>{p && p.missing < p.size ? 'Reprendre' : verb}</button> : remove && <button className="small" onClick={remove}>Supprimer</button>}
  </div>
}

function Gauges({ h }: { h: Hardware }) {
  const g = h.gpu
  const G = ({ n, v, max, t }: { n: string; v: number; max: number; t: string }) => <div className="gauge"><span>{n}</span><b>{t}</b><meter value={v} max={max} /></div>
  const go = (n: number) => (n / 1024).toFixed(1).replace('.', ',')
  return <div className="gauges">
    {g ? <><G n={g.name} v={g.vram_used} max={g.vram_total} t={`${go(g.vram_used)} / ${go(g.vram_total)} Go`} /><G n="Calcul graphique" v={g.util ?? 0} max={100} t={`${g.util ?? 0} %${g.temp ? `, ${g.temp} °C` : ''}`} /></>
      : <div className="gauge"><span>Carte graphique</span><b>Aucune carte NVIDIA détectée</b></div>}
    <G n="Mémoire vive" v={h.ram_used} max={h.ram_total} t={`${size(h.ram_used)} / ${size(h.ram_total)}`} />
    <G n="Disque libre" v={h.disk_total - h.disk_free} max={h.disk_total} t={size(h.disk_free)} />
  </div>
}
