import { ReactNode, useEffect, useRef, useState } from 'react'
import { Opt } from './api'

export const Field = ({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) => (
  <label className="field"><span>{label}</span>{children}{hint && <small className="dim">{hint}</small>}</label>
)

export const Select = ({ value, options, onChange, empty }: { value: string; options: Opt[]; onChange: (v: string) => void; empty?: string }) => (
  <select value={value} onChange={e => onChange(e.target.value)}>
    {empty !== undefined && <option value="">{empty}</option>}
    {options.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
  </select>
)

/** Champ de texte qui n'enregistre qu'en quittant le champ, pour ne pas écrire à chaque lettre. */
export function Text({ value, onSave, rows, placeholder }: { value: string; onSave: (v: string) => void; rows?: number; placeholder?: string }) {
  const [v, set] = useState(value)
  const focused = useRef(false)
  useEffect(() => { if (!focused.current) set(value) }, [value])
  const p = { value: v, placeholder, onFocus: () => { focused.current = true }, onBlur: () => { focused.current = false; if (v !== value) onSave(v) } }
  return rows ? <textarea rows={rows} {...p} onChange={e => set(e.target.value)} /> : <input {...p} onChange={e => set(e.target.value)} onKeyDown={e => e.key === 'Enter' && e.currentTarget.blur()} />
}

export function Slider({ label, value, min, max, step, unit = '', onSave }: { label: string; value: number; min: number; max: number; step: number; unit?: string; onSave: (v: number) => void }) {
  const [v, set] = useState(value)
  useEffect(() => set(value), [value])
  const done = () => { if (v !== value) onSave(v) }
  return (
    <label className="field slider"><span>{label}<output>{String(v).replace('.', ',')}{unit}</output></span>
      <input type="range" min={min} max={max} step={step} value={v} onChange={e => set(+e.target.value)} onPointerUp={done} onKeyUp={done} onBlur={done} /></label>
  )
}

export const Check = ({ label, value, onChange, hint }: { label: string; value: boolean; onChange: (v: boolean) => void; hint?: string }) => (
  <label className="check"><input type="checkbox" checked={value} onChange={e => onChange(e.target.checked)} /><span>{label}{hint && <small className="dim">{hint}</small>}</span></label>
)

export function Pick({ label, accept, onFile, className = 'small' }: { label: ReactNode; accept: string; onFile: (f: File) => void; className?: string }) {
  const ref = useRef<HTMLInputElement>(null)
  return <><button type="button" className={className} onClick={() => ref.current?.click()}>{label}</button>
    <input ref={ref} type="file" hidden accept={accept} onChange={e => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = '' }} /></>
}

export function Dialog({ title, children, close, wide }: { title: string; children: ReactNode; close: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} className={wide ? 'broad' : undefined} onClose={close} onClick={e => e.target === ref.current && close()}><div className="dialog"><h2>{title}</h2>{children}</div></dialog>
}
