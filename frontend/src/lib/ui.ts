import { create } from 'zustand'

export type Theme = 'light' | 'dark' | 'system'

function readTheme(): Theme {
  try {
    const stored = localStorage.getItem('twiggy-theme')
    if (stored === 'light' || stored === 'dark') return stored
  } catch { /* Browser storage is optional. */ }
  return 'system'
}

export const useUI = create<{
  theme: Theme
  setTheme: (theme: Theme) => void
  cartOpen: boolean
  showCart: (cartOpen: boolean) => void
  compact: boolean
  toggleCompact: () => void
  notice: { message: string; id: number } | null
  notify: (message: string) => void
  clearNotice: (id: number) => void
}>((set) => ({
  theme: readTheme(),
  setTheme: (theme) => {
    try { localStorage.setItem('twiggy-theme', theme) } catch { /* Browser storage is optional. */ }
    set({ theme })
  },
  cartOpen: false,
  showCart: (cartOpen) => set({ cartOpen }),
  compact: false,
  toggleCompact: () => set((state) => ({ compact: !state.compact })),
  notice: null,
  notify: (message) => set({ notice: message ? { message, id: Date.now() } : null }),
  clearNotice: (id) => set(state => state.notice?.id === id ? { notice: null } : state),
}))
