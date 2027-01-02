import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter/index.css'
import '@fontsource/alfa-slab-one/latin.css'
import './index.css'
import App from './App.tsx'
import { trackKeyboardInsets } from './functions/keyboardInsets'

trackKeyboardInsets()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
