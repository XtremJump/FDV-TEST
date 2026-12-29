import { Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, size, useApp } from './api'
import { Check, Field, Select, Text } from './ui'

type S = { models_dir: string; exports_dir: string; llm_provider: string; llm_url: string; llm_model: string; comfy_url: string; comfy_args: string; comfy_token: boolean; remote: boolean; vision_check: boolean; video_engine: string; voice_check: boolean; pronunciations: Record<string, string>; home: string; models_dir_actual: string; exports_dir_actual: string; llm_models: string[] }

type Remote = { ok: boolean; why: string; name?: string; vram_total?: number; packs?: string[]; choices: { id: string; name: string; role: string; size: number; vram: string }[] }

/** Carte louée : facultatif, désactivé par défaut. Le logiciel ne loue rien lui-même. */
function Rented({ s, set }: { s: S; set: (x: Partial<S>) => Promise<void> }) {
  const { say } = useApp()
  const [r, setR] = useState<Remote>()
  const [pick, setPick] = useState(['z_image', 'klein', 'wan22_14b_hd', 'relayvsr', 'rife', 'ace_step', 'sfx'])
  const [script, setScript] = useState<{ script: string; size: number }>()
  const load = () => api<Remote>('/api/remote').then(setR, e => say(e.message, true))
  useEffect(() => { load() }, [s.remote, s.comfy_url])
  const make = () => api<{ script: string; size: number }>('/api/remote/script', 'POST', { packs: pick }).then(setScript, e => say(e.message, true))
  return <section><h2>Carte graphique louée</h2>
    <p className="dim">Facultatif et payant chez un hébergeur de ton choix. Sans elle, tout reste gratuit sur ton PC. Avec elle, tes descriptions et tes images partent sur la machine louée ; le scénario et la narration restent chez toi. Seules les répliques à synchroniser avec des lèvres y sont envoyées.</p>
    <Check label="Calculer les images et les vidéos sur la carte louée" value={s.remote} onChange={v => set({ remote: v })} />
    {r && s.remote && <p className={r.ok ? '' : 'warnline'}>{r.ok ? `Connectée : ${r.name}, ${Math.round((r.vram_total ?? 0) / 1024)} Go, ${r.packs?.length} modèle(s) prêts.` : r.why}</p>}
    <h3>1. Choisis les modèles à y installer</h3>
    {r?.choices.map(c => <Check key={c.id} label={`${c.name}, ${size(c.size)}`} hint={`${c.role}.`} value={pick.includes(c.id)} onChange={v => { setPick(v ? [...pick, c.id] : pick.filter(x => x !== c.id)); setScript(undefined) }} />)}
    <h3>2. Lance ce script sur la machine</h3>
    <p className="dim">Linux avec carte NVIDIA, 24 Go conseillés. Le script contient ton mot de passe : ne le partage pas.</p>
    {script ? <><textarea readOnly rows={7} className="code" value={script.script} onFocus={e => e.target.select()} /><div className="row wrap"><button className="small" onClick={() => navigator.clipboard.writeText(script.script).then(() => say('Script copié.'), () => say('Copie impossible : sélectionne le texte.', true))}>Copier</button><small className="dim">{size(script.size)} seront téléchargés là-bas.</small></div></>
      : <div className="row"><button className="small" disabled={!pick.length} onClick={make}>Préparer le script</button>{s.comfy_token && <button className="small" onClick={() => api('/api/remote/renew', 'POST').then(() => { setScript(undefined); say('Nouveau mot de passe créé. Relance le script sur la machine.') }, e => say(e.message, true))}>Changer le mot de passe</button>}</div>}
    <h3>3. Colle son adresse</h3>
    <Field label="Adresse de la machine" hint={s.comfy_url.startsWith('http://') && !/127\.0\.0\.1|localhost/.test(s.comfy_url) ? 'Cette adresse n\'est pas chiffrée : préfère celle en https donnée par ton hébergeur.' : undefined}><Text value={s.comfy_url} placeholder="https://" onSave={v => set({ comfy_url: v.trim() })} /></Field>
    <div className="row"><button className="small" onClick={load}>Vérifier la connexion</button></div>
  </section>
}

export default function Settings() {
  const { say, options } = useApp()
  const [s, setS] = useState<S>()
  const [up, setUp] = useState<{ latest: string | null; available: boolean }>()
  const [w, setW] = useState({ a: '', b: '' })
  useEffect(() => { api<S>('/api/settings').then(setS, e => say(e.message, true)) }, [say])
  if (!s) return <div className="splash">Lecture des réglages…</div>
  const set = (x: Partial<S>) => api<S>('/api/settings', 'PUT', x).then(r => { setS(r); say('Réglage enregistré.') }, e => say(e.message, true))
  const open = (what: string) => api('/api/open', 'POST', { what }).catch(e => say(e.message, true))
  return <div className="page settings">
    <h1>Réglages</h1>
    <section><h2>Dossiers</h2>
      <p className="dim">Projets, voix et moteurs : {s.home}</p>
      <Field label="Vidéos exportées" hint={`Dossier actuel : ${s.exports_dir_actual}`}><Text value={s.exports_dir} placeholder="Laisse vide pour le dossier Vidéos" onSave={v => set({ exports_dir: v.trim() })} /></Field>
      <Field label="Modèles IA" hint={`Dossier actuel : ${s.models_dir_actual}. Les modèles déjà téléchargés ne sont pas déplacés.`}><Text value={s.models_dir} placeholder="Laisse vide pour le dossier du logiciel" onSave={v => set({ models_dir: v.trim() })} /></Field>
      <div className="row"><button className="small" onClick={() => open('exports')}>Ouvrir les vidéos</button><button className="small" onClick={() => open('modeles')}>Ouvrir les modèles</button><button className="small" onClick={() => open('journaux')}>Ouvrir les journaux</button></div>
    </section>
    <section><h2>Voix</h2>
      <Check label="Relire chaque phrase automatiquement" hint="Une phrase mal comprise est refaite jusqu'à deux fois." value={s.voice_check} onChange={v => set({ voice_check: v })} />
      <h3>Prononciations</h3><p className="dim">Écris le mot comme il doit s'entendre.</p>
      {Object.entries(s.pronunciations).map(([a, b]) => <div key={a} className="row"><span className="grow">{a} se lit « {b} »</span><button className="icon" aria-label={`Supprimer ${a}`} onClick={() => { const c = { ...s.pronunciations }; delete c[a]; set({ pronunciations: c }) }}><Trash2 size={15} /></button></div>)}
      <div className="row"><input aria-label="Mot" value={w.a} placeholder="Eagle" onChange={e => setW({ ...w, a: e.target.value })} /><input aria-label="Prononciation" value={w.b} placeholder="Igueul" onChange={e => setW({ ...w, b: e.target.value })} />
        <button className="small" disabled={!w.a.trim() || !w.b.trim()} onClick={() => { set({ pronunciations: { ...s.pronunciations, [w.a.trim()]: w.b.trim() } }); setW({ a: '', b: '' }) }}><Plus size={14} />Ajouter</button></div>
    </section>
    <section><h2>Image et vidéo</h2>
      <Check label="Contrôler chaque image et chaque plan" hint="Le modèle de scénario regarde les images, choisit la meilleure et fait refaire les plans ratés." value={s.vision_check} onChange={v => set({ vision_check: v })} />
      <p className="dim">Le choix des moteurs se fait sur la page <a href="#moteurs">Moteurs IA</a>.</p></section>
    <Rented s={s} set={set} />
    <section><h2>Avancé</h2>
      <Field label="Scénario écrit par"><Select value={s.llm_provider} options={[{ id: 'ollama', name: 'Ollama' }, { id: 'openai', name: 'LM Studio ou serveur compatible' }]} onChange={v => set({ llm_provider: v, llm_url: v === 'ollama' ? 'http://127.0.0.1:11435' : 'http://127.0.0.1:1234' })} /></Field>
      <Field label="Adresse"><Text value={s.llm_url} onSave={v => set({ llm_url: v.trim() })} /></Field>
      <Field label="Modèle" hint={s.llm_models.length ? undefined : 'Le serveur ne répond pas, ou aucun modèle n\'est installé.'}><Select value={s.llm_model} options={[...new Set([s.llm_model, ...s.llm_models])].map(m => ({ id: m, name: m }))} onChange={v => set({ llm_model: v })} /></Field>
      {!s.remote && <Field label="ComfyUI déjà installé sur ce PC" hint="Laisse vide pour utiliser celui du logiciel."><Text value={s.comfy_url} placeholder="http://127.0.0.1:8188" onSave={v => set({ comfy_url: v.trim() })} /></Field>}
      <Field label="Options de démarrage de ComfyUI"><Text value={s.comfy_args} placeholder="--lowvram" onSave={v => set({ comfy_args: v.trim() })} /></Field>
    </section>
    <section><h2>Mise à jour</h2><p>Version {options.version}. {up && (up.available ? `La version ${up.latest} est disponible.` : up.latest ? 'Tu as la dernière version.' : 'Impossible de vérifier pour le moment.')}</p>
      <div className="row"><button className="small" onClick={() => api<typeof up>('/api/update').then(setUp, e => say(e.message, true))}>Chercher une mise à jour</button>
        {up?.available && <button className="primary" onClick={() => api('/api/update', 'POST').then(() => say('La mise à jour démarre. Ferme cette fenêtre quand elle te le demande.'), e => say(e.message, true))}>Installer</button>}</div></section>
  </div>
}
