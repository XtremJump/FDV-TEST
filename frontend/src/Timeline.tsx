import { Copy, Plus, Scissors, Trash2, ZoomIn, ZoomOut } from 'lucide-react'
import { PointerEvent, useEffect, useRef, useState } from 'react'
import { clock, media, Project, useApp } from './api'
import type { Act } from './Studio'

type Drag = { kind: 'move' | 'trim'; id: string; x0: number; dx: number; moved: boolean }

export default function Timeline({ p, sel, pick, time, seek, total, act }: { p: Project; sel: string; pick: (id: string) => void; time: number; seek: (t: number) => void; total: number; act: Act }) {
  const { options } = useApp()
  const [pps, setPps] = useState(0)
  const [drag, setDrag] = useState<Drag | null>(null)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { if (!pps && box.current && total) setPps(Math.max(12, Math.min(90, (box.current.clientWidth - 40) / total))) }, [pps, total])
  const z = pps || 30
  const scenes = p.doc.scenes, lay = p.layout, W = total * z

  // Où tomberait le plan déplacé : son milieu comparé au milieu des autres.
  const target = (() => {
    if (!drag || drag.kind !== 'move') return -1
    const l = lay.find(x => x.id === drag.id)!
    const mid = l.start + l.duration / 2 + drag.dx / z
    return lay.filter(x => x.id !== drag.id && x.start + x.duration / 2 < mid).length
  })()
  const down = (e: PointerEvent, id: string, kind: Drag['kind']) => {
    if (e.button) return
    e.stopPropagation()
    ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
    setDrag({ kind, id, x0: e.clientX, dx: 0, moved: false })
  }
  const move = (e: PointerEvent) => drag && setDrag({ ...drag, dx: e.clientX - drag.x0, moved: drag.moved || Math.abs(e.clientX - drag.x0) > 4 })
  const up = () => {
    if (!drag) return
    const s = scenes.find(x => x.id === drag.id)!
    if (!drag.moved) pick(drag.id)
    else if (drag.kind === 'trim') {
      const ds = drag.dx / z, voiced = !!s.assets.voice?.seconds
      act(`/scenes/${s.id}`, 'PATCH', voiced ? { tail: Math.max(0, +(s.tail + ds).toFixed(2)) } : { duration: Math.max(1, +(s.duration + ds).toFixed(2)) })
    } else {
      const ids = scenes.map(x => x.id).filter(x => x !== drag.id)
      ids.splice(target, 0, drag.id)
      if (ids.join() !== scenes.map(x => x.id).join()) act('', 'PATCH', { order: ids })
    }
    setDrag(null)
  }
  const at = (e: PointerEvent<HTMLElement>) => seek(Math.max(0, Math.min(total - .02, (e.clientX - e.currentTarget.getBoundingClientRect().left) / z)))
  const step = [1, 2, 5, 10, 15, 30, 60, 120].find(x => x * z >= 64) ?? 300
  const cur = scenes.find(s => s.id === sel)!
  const i = scenes.indexOf(cur)
  const pos = (k: number) => ({ left: lay[k].start * z, width: Math.max(4, lay[k].duration * z - 2) })
  const dropX = target < 0 ? 0 : (() => { const o = lay.filter(x => x.id !== drag!.id); return (target < o.length ? o[target].start : total) * z })()

  return <section className="timeline">
    <div className="tools">
      <button className="small" onClick={() => act('/scenes', 'POST', { after: sel })}><Plus size={15} />Plan</button>
      <button className="small" onClick={() => act('/scenes', 'POST', { after: sel, copy: true })}><Copy size={15} />Dupliquer</button>
      <button className="small" disabled={cur.sentences.length < 2} title="Coupe entre deux phrases" onClick={() => act('/scenes', 'POST', { after: sel, split: true })}><Scissors size={15} />Couper</button>
      <button className="small" disabled={scenes.length < 2} onClick={() => act(`/scenes/${sel}`, 'DELETE')}><Trash2 size={15} />Supprimer</button>
      <span className="dim">Plan {i + 1} sur {scenes.length}, {lay[i].duration.toFixed(1).replace('.', ',')} s</span>
      <div className="spacer" />
      <button className="icon" aria-label="Dézoomer" onClick={() => setPps(Math.max(4, z / 1.4))}><ZoomOut size={16} /></button>
      <button className="icon" aria-label="Zoomer" onClick={() => setPps(Math.min(240, z * 1.4))}><ZoomIn size={16} /></button>
    </div>
    <div className="tracks">
      <div className="names"><i />{['Vidéo', 'Sous-titres', 'Voix', 'Ambiance', 'Musique'].map(n => <span key={n}>{n}</span>)}</div>
      <div className="scroll" ref={box}>
        <div className="lanes" style={{ width: W + 24 }} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)}>
          <div className="ruler" onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); at(e) }} onPointerMove={e => e.buttons === 1 && !drag && at(e)}>
            {Array.from({ length: Math.floor(total / step) + 1 }, (_, k) => <span key={k} style={{ left: k * step * z }}>{clock(k * step)}</span>)}
          </div>
          <div className="lane video">
            {scenes.map((s, k) => {
              const me = drag?.id === s.id, st = pos(k)
              return <div key={s.id} role="button" tabIndex={0} aria-label={`Plan ${k + 1}`} aria-pressed={s.id === sel} className={`clip ${s.id === sel ? 'on' : ''} ${me && drag!.moved && drag!.kind === 'move' ? 'lift' : ''} ${s.stale_image ? 'stale' : ''}`}
                onKeyDown={e => { if (e.key === 'Enter') pick(s.id); if (e.key === 'ArrowRight' && scenes[k + 1]) pick(scenes[k + 1].id); if (e.key === 'ArrowLeft' && scenes[k - 1]) pick(scenes[k - 1].id) }}
                style={{ left: st.left + (me && drag!.kind === 'move' ? drag!.dx : 0), width: Math.max(8, st.width + (me && drag!.kind === 'trim' ? drag!.dx : 0)), backgroundImage: s.assets.image ? `url("${media(p.id, s.assets.image.file)}")` : undefined }}
                onPointerDown={e => down(e, s.id, 'move')}>
                <b>{k + 1}</b>{s.motion !== 'image' && s.assets.clip && <em>vidéo</em>}
                <i className="edge" title="Étirer" onPointerDown={e => down(e, s.id, 'trim')} />
              </div>
            })}
            {drag?.kind === 'move' && drag.moved && <div className="drop" style={{ left: dropX }} />}
          </div>
          <div className="lane subs">{p.doc.brief.subtitles !== 'aucun' && scenes.flatMap((s, k) => (s.assets.voice?.lines ?? []).map((l, n) =>
            <span key={s.id + n} title={l.text} style={{ left: (lay[k].start + lay[k].voice_at + l.start) * z, width: Math.max(3, (l.end - l.start) * z - 1) }}>{l.text}</span>))}</div>
          <div className="lane voice">{scenes.map((s, k) => s.assets.voice?.seconds ? <span key={s.id} className={s.stale_voice ? 'stale' : ''} style={{ left: (lay[k].start + lay[k].voice_at) * z, width: s.assets.voice.seconds * z }} onClick={() => pick(s.id)}>{s.stale_voice ? 'texte modifié' : ''}</span>
            : s.narration.trim() && <span key={s.id} className="todo" style={pos(k)} onClick={() => pick(s.id)}>à lire</span>)}</div>
          <div className="lane amb">{scenes.map((s, k) => (s.ambience !== 'aucune' || s.assets.sfx) && <span key={s.id} style={pos(k)} onClick={() => pick(s.id)}>{s.assets.sfx ? 'Bruitage' : options.ambiences.find(a => a.id === s.ambience)?.name}</span>)}</div>
          <div className="lane music">{p.doc.music && <span style={{ left: 0, width: W }}>{p.doc.music.name ?? (p.doc.music.origin === 'ia' ? 'Musique composée par IA' : 'Nappe simple')}</span>}</div>
          <div className="head" style={{ left: time * z }} />
        </div>
      </div>
    </div>
  </section>
}
