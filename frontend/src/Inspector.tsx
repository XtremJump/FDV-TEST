import { BookmarkPlus, ImagePlus, Mic, Plus, RotateCcw, Trash2, Volume2, WandSparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, Job, LibItem, Line, media, Project, Scene, useApp } from './api'
import type { Act } from './Studio'
import { Check, Dialog, Field, Pick, Select, Slider, Text } from './ui'
import { VoicePicker } from './VoicePicker'

const ENGINE: Record<string, string> = { voxcpm2: 'VoxCPM2', qwen3: 'Qwen3-TTS', legeres: 'la voix de secours légère' }
let playing: HTMLAudioElement | null = null
export function listen(url: string) { playing?.pause(); playing = new Audio(url); playing.play().catch(() => {}) }

export default function Inspector({ p, scene: s, index, act, jobs }: { p: Project; scene: Scene; index: number; act: Act; jobs: Job[] }) {
  const [tab, setTab] = useState<'image' | 'voix' | 'son' | 'projet'>('image')
  const { options, voices } = useApp()
  const set = (x: Partial<Scene>) => act(`/scenes/${s.id}`, 'PATCH', x)
  const brief = (x: object) => act('', 'PATCH', { brief: x })
  const mine = (kind: string) => jobs.some(j => j.kind === kind && (!j.params.scene || j.params.scene === s.id))
  const send = (kind: string, file: File, extra: Record<string, string> = {}) => {
    const f = new FormData()
    Object.entries({ kind, scene: s.id, ...extra }).forEach(([k, v]) => f.append(k, v))
    f.append('file', file)
    act('/import', 'POST', f)
  }
  const [ask, setAsk] = useState('')
  const [face, setFace] = useState<{ id: string; file: File } | null>(null)
  const b = p.doc.brief, ch = p.doc.script.characters, places = p.doc.script.places ?? [], im = s.assets.image
  return <aside className="inspector">
    <div className="tabs slim" role="tablist">{([['image', 'Image'], ['voix', 'Voix'], ['son', 'Son'], ['projet', 'Projet']] as const).map(([k, n]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{n}</button>)}</div>
    <div className="fields" key={tab === 'projet' ? 'p' : s.id + tab}>
      {tab !== 'projet' && <h2>Plan {index + 1}</h2>}

      {tab === 'image' && <>
        <Field label="Ce que l'on voit"><Text rows={5} value={s.visual} placeholder="Sujet, action, décor, lumière. L'anglais donne de meilleures images." onSave={v => set({ visual: v })} /></Field>
        {s.stale_image && <p className="warnline">La description a changé depuis cette image.</p>}
        <div className="row wrap">
          <button className="small" disabled={mine('image') || !s.visual.trim()} onClick={() => act('/run/image', 'POST', { scene: s.id })}><RotateCcw size={14} />{s.assets.image ? 'Autre image' : "Créer l'image"}</button>
          <button className="small" disabled={mine('clip') || !s.assets.image} onClick={() => act('/run/clip', 'POST', { scene: s.id })}><WandSparkles size={14} />{s.assets.clip ? 'Refaire la vidéo' : 'Animer en vidéo'}</button>
          <Pick label={<><ImagePlus size={14} />Importer</>} accept="image/png,image/jpeg,image/webp,image/bmp,video/mp4,video/quicktime,video/webm,.mkv,.avi" onFile={f => send(f.type.startsWith('image') ? 'image' : 'clip', f)} />
        </div>
        {im?.tries && im.tries.length > 1 && <div className="tries" role="radiogroup" aria-label="Essais d'image">{im.tries.map(t => <button key={t.n} role="radio" aria-checked={t.file === im.file} title={t.issues || 'Aucun défaut repéré'} onClick={() => act(`/scenes/${s.id}/try`, 'POST', { n: t.n })}>
          <img src={media(p.id, t.file)} alt={`Essai ${t.n + 1}`} />{t.score !== null && <small>{String(t.score).replace('.', ',')}</small>}</button>)}</div>}
        {im?.issues && <p className="warnline">Repéré sur l'image : {im.issues}</p>}
        {s.assets.clip?.issues && <p className="warnline">Repéré sur la vidéo : {s.assets.clip.issues}</p>}
        {!s.assets.clip && s.assets.clip_refused && <p className="warnline">La vidéo IA de ce plan a été écartée ({s.assets.clip_refused.issues || 'défaut visible'}). L'image en mouvement la remplace.</p>}
        <Field label="Mouvement dans la vidéo"><Text rows={2} value={s.motion_prompt} placeholder="Ce qui bouge dans le plan" onSave={v => set({ motion_prompt: v })} /></Field>
        <div className="two">
          <Field label="Utiliser"><Select value={s.motion} options={[{ id: 'auto', name: 'Selon la qualité' }, { id: 'video', name: 'La vidéo IA' }, { id: 'image', name: "L'image animée" }]} onChange={v => set({ motion: v })} /></Field>
          <Field label="Caméra"><Select value={s.camera} options={options.cameras} onChange={v => set({ camera: v })} /></Field>
          <Field label="Cadrage"><Select value={s.shot} options={options.shots} onChange={v => set({ shot: v })} /></Field>
          <Field label="Transition après"><Select value={s.transition} options={options.transitions} onChange={v => set({ transition: v })} /></Field>
        </div>
        <Field label="Lumière"><Text value={s.light} placeholder="golden hour, soft haze" onSave={v => set({ light: v })} /></Field>
        <Field label="Couleurs"><Select value={s.grade ?? ''} empty="Comme le projet" options={options.grades} onChange={v => set({ grade: v || null })} /></Field>
        {s.assets.clip && <Slider label="Vitesse de la vidéo" value={s.clip_speed} min={.25} max={4} step={.05} unit="×" onSave={v => set({ clip_speed: v })} />}
        {places.length > 0 && <Field label="Décor"><Select value={s.place ?? ''} empty="Aucun en particulier" options={places} onChange={v => set({ place: v })} /></Field>}
        {ch.length > 0 && <fieldset><legend>Personnages présents</legend>{ch.map(c => <Check key={c.id} label={c.name} value={s.characters.includes(c.id)} onChange={v => set({ characters: v ? [...s.characters, c.id] : s.characters.filter(x => x !== c.id) })} />)}</fieldset>}
      </>}

      {tab === 'voix' && <>
        <Field label="Narration"><Text rows={5} value={s.narration} placeholder="Laisse vide pour un plan sans voix" onSave={v => set({ narration: v })} /></Field>
        {(s.dialogue ?? []).map((l, k) => { const put = (x: object) => set({ dialogue: s.dialogue.map((y, j) => j === k ? { ...y, ...x } : y) }); return <div key={k} className="sentence">
          <div className="row"><select aria-label="Personnage" value={l.who} onChange={e => put({ who: e.target.value })}>{ch.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
            <select aria-label="Émotion" value={l.emotion} onChange={e => put({ emotion: e.target.value })}>{options.emotions.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
            <button className="icon" aria-label="Supprimer la réplique" onClick={() => set({ dialogue: s.dialogue.filter((_, j) => j !== k) })}><Trash2 size={15} /></button></div>
          <Text rows={2} value={l.text} placeholder="Ce que dit le personnage. Termine par — s'il est coupé." onSave={v => put({ text: v })} /></div> })}
        {ch.length > 0 && <button className="small" onClick={() => set({ dialogue: [...(s.dialogue ?? []), { who: s.characters[0] ?? ch[0].id, text: '...', emotion: 'neutre' }] })}><Plus size={14} />Faire parler un personnage</button>}
        <div className="row"><input value={ask} placeholder="Consigne : plus court, plus dramatique…" onChange={e => setAsk(e.target.value)} /><button className="small" disabled={!ask.trim() || mine('rewrite')} onClick={() => act('/run/rewrite', 'POST', { scene: s.id, instruction: ask }).then(ok => ok && setAsk(''))}>Réécrire</button></div>
        <div className="two">
          <VoicePicker label="Voix" value={s.voice ?? ''} empty="Comme le projet" onChange={v => set({ voice: v || null })} />
          <Field label="Émotion"><Select value={s.emotion} options={options.emotions} onChange={v => set({ emotion: v })} /></Field>
        </div>
        <button className="wide" disabled={mine('voices') || !(s.narration.trim() || s.dialogue?.length)} onClick={() => act('/run/voices', 'POST', { scene: s.id })}><Mic size={15} />{mine('voices') ? 'Lecture en cours…' : s.assets.voice ? 'Appliquer à la voix du plan' : 'Lire ce plan'}</button>
        {s.sentences.map((t, k) => <SentenceRow key={t + k} text={t} line={s.assets.voice?.lines.find(l => l.text === t)} opts={s.line_opts[t] ?? {}} sid={s.id} pid={p.id} busy={mine('voices')} act={act} />)}
      </>}

      {tab === 'son' && <>
        <Field label="Ambiance"><Select value={s.ambience} options={options.ambiences} onChange={v => set({ ambience: v })} /></Field>
        <Field label="Bruitage" hint="En anglais, un seul bruit précis."><Text value={s.sfx} placeholder="heavy wooden door creaking" onSave={v => set({ sfx: v })} /></Field>
        {(s.sounds ?? []).map((x, k) => { const put = (y: object) => set({ sounds: s.sounds.map((z, j) => j === k ? { ...z, ...y } : z) }); const done = s.assets.sounds?.find(y => y.what === x.what); return <div key={k} className="sentence">
          <Text value={x.what} placeholder="heavy footsteps on wet mud" onSave={v => put({ what: v })} />
          <div className="row"><select aria-label="Moment" value={x.when} onChange={e => put({ when: e.target.value })}>{options.moments.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
            <button className="icon" aria-label="Écouter" disabled={!done} onClick={() => listen(media(p.id, done!.file))}><Volume2 size={16} /></button>
            <button className="icon" aria-label="Supprimer le bruitage" onClick={() => set({ sounds: s.sounds.filter((_, j) => j !== k) })}><Trash2 size={15} /></button></div></div> })}
        <div className="row wrap"><button className="small" onClick={() => set({ sounds: [...(s.sounds ?? []), { what: '', when: 'debut' }] })}><Plus size={14} />Bruit d'une action</button>
          <button className="small" disabled={mine('sounds')} onClick={() => act('/run/sounds')}>{mine('sounds') ? 'Création en cours…' : 'Créer les sons'}</button></div>
        <div className="row"><Pick label="Importer un bruitage" accept="audio/*" onFile={f => send('sfx', f)} />{s.assets.sfx && <button className="small" onClick={() => listen(media(p.id, s.assets.sfx!.file))}><Volume2 size={14} />Écouter</button>}</div>
        <Slider label="Volume de la voix" value={s.volume} min={0} max={2} step={.05} onSave={v => set({ volume: v })} />
        <Slider label="Volume de l'ambiance" value={s.ambience_volume} min={0} max={2} step={.05} onSave={v => set({ ambience_volume: v })} />
        <Slider label="Silence après la voix" value={s.tail} min={0} max={10} step={.1} unit=" s" onSave={v => set({ tail: v })} />
      </>}

      {tab === 'projet' && <>
        <h2>Voix et rythme</h2>
        <VoicePicker label="Narrateur" value={b.voice} onChange={v => brief({ voice: v })} />
        {p.doc.scenes.some(x => x.stale_voice && x.assets.voice) && <p className="warnline">Le texte ou la voix a changé : mets les voix à jour pour l'entendre dans la vidéo.</p>}
        <Slider label="Vitesse de lecture" value={b.speed} min={.7} max={1.4} step={.01} unit="×" onSave={v => brief({ speed: v })} />
        <Slider label="Ton" value={b.pitch} min={-4} max={4} step={.5} unit=" demi-tons" onSave={v => brief({ pitch: v })} />
        <div className="row wrap"><button className="small" disabled={mine('voices')} onClick={() => act('/run/voices')}><Mic size={14} />Mettre à jour toutes les voix</button>
          <a className={`button small ${p.doc.scenes.some(x => x.assets.voice) ? '' : 'off'}`} href={`/api/projects/${p.id}/narration.wav`} download>Narration en WAV</a></div>
        <h2>Musique</h2>
        <Field label="Ambiance musicale"><Text rows={2} value={p.doc.script.music} placeholder="cinematic, strings, slow, emotional" onSave={v => act('', 'PATCH', { script: { music: v } })} /></Field>
        <Field label="Source"><Select value={b.music} options={[{ id: 'ia', name: 'Composée par IA' }, { id: 'nappe', name: 'Nappe simple, sans IA' }, { id: 'aucune', name: 'Aucune' }, ...(b.music === 'import' ? [{ id: 'import', name: 'Fichier importé' }] : [])]} onChange={v => brief({ music: v }).then(() => act('/run/music'))} /></Field>
        <div className="row wrap"><button className="small" disabled={mine('music') || b.music === 'aucune'} onClick={() => b.music === 'import' ? brief({ music: 'ia' }).then(() => act('/run/music')) : act('/run/music')}>Autre musique</button>
          <Pick label="Importer" accept="audio/*" onFile={f => send('music', f)} />{p.doc.music && <button className="small" onClick={() => listen(media(p.id, p.doc.music!.file))}><Volume2 size={14} />Écouter</button>}</div>
        <Slider label="Volume de la musique" value={b.music_volume} min={0} max={1} step={.05} onSave={v => brief({ music_volume: v })} />
        <Slider label="Volume des ambiances" value={b.ambience_volume} min={0} max={1} step={.05} onSave={v => brief({ ambience_volume: v })} />
        <h2>Image</h2>
        <div className="two">
          <Field label="Format"><Select value={b.format} options={options.formats.map(f => ({ id: f, name: f }))} onChange={v => brief({ format: v })} /></Field>
          <Field label="Couleurs"><Select value={b.grade} options={options.grades} onChange={v => brief({ grade: v })} /></Field>
          <Field label="Style"><Select value={b.style} options={options.styles} onChange={v => brief({ style: v })} /></Field>
          <Field label="Qualité"><Select value={b.quality} options={options.qualities} onChange={v => brief({ quality: v })} /></Field>
        </div>
        <Check label="Grain de pellicule" value={b.grain} onChange={v => brief({ grain: v })} /><Check label="Bords assombris" value={b.vignette} onChange={v => brief({ vignette: v })} />
        <h2>Textes à l'écran</h2>
        <Field label="Sous-titres"><Select value={b.subtitles} options={options.subtitles} onChange={v => brief({ subtitles: v })} /></Field>
        <Check label="Afficher le titre au début" value={b.title_card} onChange={v => brief({ title_card: v })} />
        <Field label="Texte de fin"><Text value={b.outro} placeholder="Abonne-toi pour la suite" onSave={v => brief({ outro: v })} /></Field>
        <h2>Personnages</h2>
        <p className="dim">Le portrait sert de modèle pour garder le même visage d'un plan à l'autre.</p>
        {ch.map(c => <div key={c.id} className="person">
          {c.ref ? <img src={media(p.id, c.ref)} alt="" /> : <div className="noimg" />}
          <div><Text value={c.name} onSave={v => act('', 'PATCH', { script: { characters: [{ ...c, name: v }] } })} /><Text rows={2} value={c.look} placeholder="Âge, visage, cheveux, vêtements" onSave={v => act('', 'PATCH', { script: { characters: [{ ...c, look: v }] } })} />
            <Select value={c.voice ?? ''} empty="Voix du narrateur" options={voices} onChange={v => act('', 'PATCH', { script: { characters: [{ ...c, voice: v }] } })} />
            <div className="row wrap"><button className="small" disabled={!c.look.trim() || jobs.some(j => j.params.character === c.id)} onClick={() => act('/run/character', 'POST', { character: c.id })}>Créer le portrait</button>
              <Pick label="Importer" accept="image/*" onFile={f => setFace({ id: c.id, file: f })} /><Keep pid={p.id} kind="personnage" item={c.id} /><button className="icon" aria-label="Supprimer" onClick={() => act('', 'PATCH', { remove_character: c.id })}><Trash2 size={15} /></button></div></div>
        </div>)}
        <button className="small" onClick={() => act('', 'PATCH', { script: { characters: [{ name: 'Nouveau personnage', look: '' }] } })}><Plus size={14} />Ajouter</button>
        <h2>Décors</h2>
        <p className="dim">La même description est répétée dans tous les plans du décor.</p>
        {places.map(c => { const save = (x: object) => act('', 'PATCH', { script: { places: [{ ...c, ...x }] } }); return <div key={c.id} className="person">
          {c.ref ? <img src={media(p.id, c.ref)} alt="" /> : <div className="noimg" />}
          <div><Text value={c.name} onSave={v => save({ name: v })} /><Text rows={3} value={c.look} placeholder="Relief, architecture, matières, couleurs" onSave={v => save({ look: v })} /><Text value={c.light} placeholder="Heure et météo" onSave={v => save({ light: v })} />
            <Check label="Intérieur" value={c.inside} onChange={v => save({ inside: v })} />
            <div className="row wrap"><button className="small" disabled={!c.look.trim() || jobs.some(j => j.params.place === c.id)} onClick={() => act('/run/place', 'POST', { place: c.id })}>Créer l'image</button>
              <Pick label="Importer" accept="image/*" onFile={f => send('place', f, { place: c.id })} /><Keep pid={p.id} kind="decor" item={c.id} /><button className="icon" aria-label="Supprimer le décor" onClick={() => act('', 'PATCH', { remove_place: c.id })}><Trash2 size={15} /></button></div></div>
        </div> })}
        <button className="small" onClick={() => act('', 'PATCH', { script: { places: [{ name: 'Nouveau décor', look: '' }] } })}><Plus size={14} />Ajouter</button>
        <h2>Bibliothèque</h2>
        <Shelf p={p} act={act} />
        <h2>Scénario</h2>
        <ConfirmButton label="Réécrire tout le scénario" warn="Tous les plans actuels seront remplacés." run={() => act('/run/script')} />
      </>}
    </div>
    {face && <Dialog title="Utiliser ce visage ?" close={() => setFace(null)}>
      <p>Le visage d'une personne réelle ne peut servir qu'avec son accord.</p>
      <div className="row end"><button onClick={() => setFace(null)}>Annuler</button><button className="primary" onClick={() => { send('character', face.file, { character: face.id, consent: 'oui' }); setFace(null) }}>J'ai son accord, ou ce n'est pas une personne réelle</button></div></Dialog>}
  </aside>
}

/** Garde un personnage, un décor ou le style du projet pour d'autres vidéos. */
function Keep({ pid, kind, item, label }: { pid: string; kind: string; item?: string; label?: string }) {
  const { say } = useApp()
  return <button className={label ? 'small' : 'icon'} title="Garder dans la bibliothèque" aria-label={label ?? 'Garder dans la bibliothèque'} onClick={() => api<LibItem>('/api/library', 'POST', { project: pid, kind, item }).then(x => { say(`« ${x.name} » est dans ta bibliothèque.`); dispatchEvent(new Event('bibliotheque')) }, e => say(e.message, true))}>
    <BookmarkPlus size={15} />{label}</button>
}

const SHELF: Record<string, string> = { personnage: 'Personnage', decor: 'Décor', style: 'Style' }
function Shelf({ p, act }: { p: Project; act: Act }) {
  const { say } = useApp()
  const [items, set] = useState<LibItem[]>([])
  const load = () => api<LibItem[]>('/api/library').then(set).catch(() => {})
  useEffect(() => { load(); addEventListener('bibliotheque', load); return () => removeEventListener('bibliotheque', load) }, [])
  return <><p className="dim">Personnages, décors et styles gardés d'une vidéo à l'autre.</p>
    {items.map(x => <div key={x.id} className="row shelf">{x.image ? <img src={`/bibliotheque/${x.image}`} alt="" /> : <i />}<span className="grow">{x.name}<small className="dim">{SHELF[x.kind]}</small></span>
      <button className="small" onClick={() => act(`/library/${x.id}`)}>Utiliser</button><button className="icon" aria-label={`Retirer ${x.name}`} onClick={() => api(`/api/library/${x.id}`, 'DELETE').then(load, e => say(e.message, true))}><Trash2 size={15} /></button></div>)}
    <Keep pid={p.id} kind="style" label="Garder le style de cette vidéo" /></>
}

function SentenceRow({ text, line, opts, sid, pid, busy, act }: { text: string; line?: Line; opts: { emotion?: string; style?: string }; sid: string; pid: string; busy: boolean; act: Act }) {
  const { options } = useApp()
  const redo = (x: object) => act('/line', 'POST', { scene: sid, text, ...x })
  return <div className={`sentence ${line?.doubt ? 'doubt' : ''}`}>
    <p>{text}</p>
    {line && <small className="dim">Lu par {ENGINE[line.engine] ?? line.engine}</small>}
    {line?.doubt && <p className="warnline">Prononciation à vérifier. Entendu : « {line.heard} »</p>}
    <div className="row wrap">
      <button className="icon" aria-label="Écouter la phrase" disabled={!line} onClick={() => listen(media(pid, `voix/${line!.file}`))}><Volume2 size={16} /></button>
      <button className="small" disabled={busy || !line} onClick={() => redo({ retake: true })}><RotateCcw size={14} />Autre prise</button>
      <select aria-label="Émotion de la phrase" disabled={busy} value={opts.emotion ?? ''} onChange={e => redo({ emotion: e.target.value })}><option value="">Émotion du plan</option>{options.emotions.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
    </div>
    <Text value={opts.style ?? ''} placeholder="Intonation libre, en anglais : slow, sad" onSave={v => redo({ style: v })} />
  </div>
}

function ConfirmButton({ label, warn, run }: { label: string; warn: string; run: () => void }) {
  const [on, set] = useState(false)
  return on ? <div className="banner"><p>{warn}</p><button className="small danger" onClick={() => { set(false); run() }}>Remplacer</button><button className="small" onClick={() => set(false)}>Garder</button></div> : <button className="small" onClick={() => set(true)}>{label}</button>
}
