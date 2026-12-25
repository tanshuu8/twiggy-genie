import { AnimatePresence, motion } from 'framer-motion'
import { AlertCircle, ArrowRight, ChefHat, LoaderCircle, Monitor, Moon, Sun, X } from 'lucide-react'
import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Link } from 'react-router'
import { useUI, type Theme } from '@/lib/ui'

export function Brand({ label = true }: { label?: boolean }) {
  return <span className="brand"><img src="/genie.svg" width="38" height="38" alt="" />{label && <span>Twiggy<span className="brand-genie"> Genie</span></span>}</span>
}

export function ThemeButton() {
  const theme = useUI(state => state.theme)
  const setTheme = useUI(state => state.setTheme)
  const Icon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor
  const options: Theme[] = ['system', 'light', 'dark']
  return <button className="icon-button" type="button" title={'Theme: ' + theme} aria-label={'Change theme. Current: ' + theme} onClick={() => setTheme(options[(options.indexOf(theme) + 1) % options.length] ?? 'system')}><Icon size={19} /></button>
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return <div className="loading" role="status"><LoaderCircle size={19} className="spin" />{label}</div>
}

export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="alert" role="alert"><AlertCircle size={18} /><div>{message}{retry && <button className="text-action" onClick={retry}>Try again</button>}</div></div>
}

export function EmptyState({ title, detail, link }: { title: string; detail?: string; link?: { to: string; label: string } }) {
  return <div className="empty-state"><span className="empty-symbol"><ChefHat size={26} strokeWidth={1.5} /></span>
    <h3>{title}</h3>{detail && <p>{detail}</p>}{link && <Link className="text-action" to={link.to}>{link.label}<ArrowRight size={15} /></Link>}</div>
}

export function Modal({ title, children, onClose, sheet = false, busy = false }: {
  title: string; children: ReactNode; onClose: () => void; sheet?: boolean; busy?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const label = useId()
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} className={sheet ? 'modal sheet' : 'modal'} aria-labelledby={label}
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}
    onClick={event => { if (event.target === event.currentTarget && !busy) onClose() }}>
    <motion.div className="modal-inner glass" initial={{ opacity: 0, y: 12, scale: .99 }} animate={{ opacity: 1, y: 0, scale: 1 }}>
      <div className="modal-heading"><h2 id={label}>{title}</h2><button type="button" className="icon-button" aria-label={'Close ' + title} onClick={onClose} disabled={busy}><X size={20} /></button></div>
      {children}
    </motion.div>
  </dialog>
}

export function Toast() {
  const notice = useUI(state => state.notice)
  const clear = useUI(state => state.clearNotice)
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => clear(notice.id), 2400)
    return () => window.clearTimeout(timer)
  }, [notice, clear])
  return <AnimatePresence>{notice && <motion.div role="status" className="toast glass" initial={{ y: 10, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ opacity: 0 }}>{notice.message}</motion.div>}</AnimatePresence>
}
