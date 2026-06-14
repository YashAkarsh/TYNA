import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import SettingsWindow from './components/SettingsWindow.jsx'
import './index.css'
import './pipecat-client.js'

const searchParams = new URLSearchParams(window.location.search);
const isSettings = searchParams.has('settings');

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    {isSettings ? <SettingsWindow /> : <App />}
  </React.StrictMode>,
)
