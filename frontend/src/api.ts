import { createContext, useContext } from 'react'

export type Opt = { id: string; name: string; note?: string }
export type Line = { text: string; start: number; end: number; engine: string; doubt: boolean; wer: number | null; heard: string; file: string; takes: number }
export type Media = { file: string; origin: string; name?: string } | null
export type Scene = {
  id: string; chapter: string; title: string; narration: string; voice: string | null; emotion: string; speed: number | null
  line_opts: Record<string, { take?: number; emotion?: string; style?: string }>; visual: string; motion_prompt: string; shot: string; camera: string; light: string
  nature: string; sources: string[]; checks: string[]; characters: string[]; ambience: string; sfx: string; transition: string; motion: string; tail: number
  clip_speed: number; duration: number; seed: number; volume: number; ambience_volume: number; grade: string | null; corrected?: string
  assets: { image?: Media; clip?: Media; sfx?: Media; voice?: { file: string; seconds: number; lines: Line[] } | null }
  stale_image: boolean; stale_voice: boolean; sentences: string[]
}
export type Brief = {
  prompt: string; mode: string; source_text: string; duration: number; type: string; style: string; voice: string; speed: number; pitch: number; format: string; quality: string
  subtitles: string; research: boolean; review: boolean; grade: string; grain: boolean; vignette: boolean; title_card: boolean; outro: string; music: string; music_volume: number; ambience_volume: number
}
export type Character = { id: string; name: string; look: string; ref?: string }
export type Doc = {
  brief: Brief; script: { title: string; synopsis: string; look: string; music: string; characters: Character[]; facts: { text: string; source: string }[] }
  sources: { id: string; title: string; url: string }[]; scenes: Scene[]; music: Media; warnings: string[]
  render: { file: string; at: number; duration: number; size: number[] } | null; preview?: { file: string; at: number; duration: number }
}
export type Project = { id: string; title: string; updated: number; doc: Doc; layout: { id: string; start: number; duration: number; voice_at: number }[]; busy: boolean }
export type Job = { id: string; kind: string; project_id: string | null; params: Record<string, string>; status: string; progress: number; message: string; error: string; created: number; started: number; finished: number }
export type Hardware = { gpu: { name: string; vram_total: number; vram_used: number; util: number; temp: number; driver: string } | null; ram_total: number; ram_used: number; cpu: number; disk_free: number; disk_total: number }
export type Status = { hardware: Hardware; jobs: Job[]; llm: boolean }
export type Voice = { id: string; name: string; description: string; kind: string; gender: string; ready: boolean; version?: number; chosen?: number; scores?: number[]; consent?: { proprietaire: string; date: string } }
export type Options = {
  version: string; brief: Brief; types: Opt[]; styles: Opt[]; cameras: Opt[]; shots: Opt[]; transitions: Opt[]; ambiences: Opt[]; grades: Opt[]; subtitles: Opt[]; emotions: Opt[]
  qualities: Opt[]; formats: string[]; profiles: (Opt & { format: string; size: number[]; subtitles: string })[]
}

export async function api<T = unknown>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const form = body instanceof FormData
  let r: Response
  try {
    r = await fetch(path, { method, headers: { 'x-fdv': '1', ...(body && !form ? { 'content-type': 'application/json' } : {}) }, body: form ? body : body ? JSON.stringify(body) : undefined })
  } catch {
    throw new Error('Le logiciel ne répond pas. Ferme cette fenêtre et relance FDV Studio.')
  }
  const d = await r.json().catch(() => null)
  if (!r.ok) throw new Error(typeof d?.detail === 'string' ? d.detail : `Erreur ${r.status}`)
  return d as T
}

export const media = (pid: string, file: string) => `/media/${pid}/${file}`
export const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
export const size = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1).replace('.', ',')} Go` : `${Math.round(n / 1e6)} Mo`)
export const active = (j: Job) => j.status === 'queued' || j.status === 'running'

type Shared = { options: Options; status: Status | null; voices: Voice[]; reloadVoices: () => void; refresh: () => void; say: (m: string, bad?: boolean) => void; go: (hash: string) => void }
export const Ctx = createContext<Shared>(null!)
export const useApp = () => useContext(Ctx)

export const KINDS: Record<string, string> = {
  script: 'Scénario', generate: 'Vidéo complète', voices: 'Voix', image: 'Image', clip: 'Plan vidéo', character: 'Personnage', music: 'Musique', rewrite: 'Réécriture', render: 'Montage',
  download: 'Téléchargement', install: 'Installation', voice_candidates: 'Création de voix', voice_prepare: 'Extraits des voix', voice_sample: 'Essai de voix', voice_bench: 'Mesure de la voix',
}
