import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import './styles/index.css'
import './i18n'
import App from './App'

const root = document.getElementById('root')
if (!root) throw new Error('The page is missing its #root element.')

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
