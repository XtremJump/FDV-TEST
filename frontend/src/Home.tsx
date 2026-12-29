import { Copy, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, media, useApp } from './api'
import { Dialog } from './ui'

type Row = { id: string; title: string; updated: number; scenes: number; type: string; format: string; poster: string | null; render: unknown }

export const TEMPLATES = [
  ['dinos', 'La fin des dinosaures', 'documentaire-science', '16:9', 120, "Documentaire immersif sur la disparition des dinosaures, avec des images photoréalistes, une narration masculine et une musique cinématographique."],
  ['paris', 'Paris au Moyen Âge', 'documentaire-histoire', '16:9', 180, "L'histoire de Paris au Moyen Âge, avec une reconstitution réaliste des rues, des habitants, des marchés et des bâtiments de l'époque."],
  ['tiktok', 'Fait insolite TikTok', 'tiktok', '9:16', 35, "Raconte un fait historique étonnant et vrai que presque personne ne connaît, avec une accroche très forte."],
  ['peur', 'Histoire qui fait peur', 'horreur', '9:16', 60, "Une histoire courte et angoissante : un gardien de phare reçoit chaque nuit un appel radio de lui-même."],
  ['fauves', 'Une journée avec les lions', 'documentaire-animalier', '16:9', 120, "Une journée dans la vie d'un groupe de lions en savane, de la chasse au repos."],
  ['auto', 'Bande-annonce automobile', 'automobile', '21:9', 40, "Présentation spectaculaire d'une voiture de sport imaginaire sur une route de montagne au lever du soleil, sans marque."],
] as const

export default function Home() {
  const { options, go, say } = useApp()
  const [rows, setRows] = useState<Row[]>()
  const [del, setDel] = useState<Row | null>(null)
  const load = () => api<Row[]>('/api/projects').then(setRows, e => say(e.message, true))
  useEffect(() => { load() }, [])
  const type = (id: string) => options.types.find(t => t.id === id)?.name ?? ''
  return (
    <div className="page">
      <header className="head"><h1>Mes projets</h1><button className="primary" onClick={() => go('creer')}><Plus size={18} />Nouveau projet</button></header>
      {rows?.length === 0 && <p className="empty">Aucun projet pour l'instant. Décris une idée, ou pars d'un modèle ci-dessous.</p>}
      <div className="grid">
        {rows?.map(r => (
          <article key={r.id} className="card">
            <a href={`#projet/${r.id}`} className="thumb">{r.poster ? <img src={`${media(r.id, r.poster)}?${r.updated}`} alt="" /> : <span>{r.scenes ? `${r.scenes} plans` : 'Pas encore généré'}</span>}</a>
            <div className="cardbody"><a href={`#projet/${r.id}`}><b>{r.title}</b></a><small className="dim">{type(r.type)}, {r.format}{r.render ? ', exporté' : ''}</small>
              <div className="row end">
                <button className="icon" title="Dupliquer" onClick={() => api(`/api/projects/${r.id}/duplicate`, 'POST').then(load, e => say(e.message, true))}><Copy size={16} /></button>
                <button className="icon" title="Supprimer" onClick={() => setDel(r)}><Trash2 size={16} /></button>
              </div></div>
          </article>
        ))}
      </div>
      <h2 className="sec">Partir d'un modèle</h2>
      <div className="templates">
        {TEMPLATES.map(([id, name, t, f, d, p]) => (
          <a key={id} href={`#creer/${id}`} className="template"><b>{name}</b><p>{p}</p><small className="dim">{type(t)}, {f}, {d} s</small></a>
        ))}
      </div>
      {del && <Dialog title={`Supprimer « ${del.title} » ?`} close={() => setDel(null)}>
        <p>Les images, les voix et les plans de ce projet seront effacés. Les vidéos déjà exportées restent dans leur dossier.</p>
        <div className="row end"><button onClick={() => setDel(null)}>Garder</button>
          <button className="danger" onClick={() => api(`/api/projects/${del.id}`, 'DELETE').then(() => { setDel(null); load() }, e => say(e.message, true))}>Supprimer</button></div>
      </Dialog>}
    </div>
  )
}
