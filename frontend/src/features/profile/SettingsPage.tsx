import { ArrowRight, KeyRound, MapPin, Monitor, Moon, Sun, UserRound } from 'lucide-react'
import { Link } from 'react-router'
import { useUI, type Theme } from '@/lib/ui'

const themes = [{ value: 'system', icon: Monitor, label: 'System' }, { value: 'light', icon: Sun, label: 'Light' }, { value: 'dark', icon: Moon, label: 'Dark' }] as const
const links = [
  { to: '/profile', label: 'Personal details and preferences', icon: UserRound },
  { to: '/addresses', label: 'Delivery addresses', icon: MapPin },
  { to: '/settings/mcp', label: 'Developer integration', icon: KeyRound },
]

export function SettingsPage() {
  const theme = useUI(state => state.theme)
  const setTheme = useUI(state => state.setTheme)
  return <section className="content-page settings-page">
    <header className="page-title"><h1>Settings</h1><p>Manage your account and how Twiggy Genie looks.</p></header>
    <section className="account-card"><h2>Appearance</h2>
      <div className="theme-options">{themes.map(({ value, label, icon: Icon }) => <button key={value} className="chip" aria-pressed={theme === value} onClick={() => setTheme(value as Theme)}><Icon size={18} />{label}</button>)}</div>
    </section>
    <div className="settings-links">{links.map(({ to, label, icon: Icon }) => <Link to={to} key={to} className="account-card"><Icon size={21} /><span>{label}</span><ArrowRight size={18} /></Link>)}</div>
  </section>
}
