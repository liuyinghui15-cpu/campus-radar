import { useEffect, useRef } from 'react'
import shell from './preview/shell.html?raw'
import { mountApprovedPreview } from './preview/app.js'
import './preview/home-motion.css'
import './preview/style.css'
import './preview/personal-time.css'
import './preview/connection-settings.css'
import './preview/muse.css'
import './preview/user-status.css'
import './preview/account.css'
import './preview/today.css'
import './preview/message-center.css'
import './preview/reminder-controls.css'

/** Preserve the signed-off DOM, CSS and motion while migrating into React/Vite. */
export default function App() {
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!host.current) return
    host.current.innerHTML = shell
    const dispose = mountApprovedPreview()
    return () => { dispose(); host.current?.replaceChildren() }
  }, [])
  return <div ref={host} />
}
