import React, { useState, useEffect, useRef } from 'react';
import { getCurrentWindow } from '@tauri-apps/api/window';
import './SettingsWindow.css';

export default function SettingsWindow() {
  const [settings, setSettings] = useState({
    wakeup_hotkey: 'TAB',
    greeting_message: true,
    exit_message: true,
    microphone: 'Mic 1',
    output_device: 'Mic 1',
    confirm_exit: true,
    allow_fs: true,
    allow_power: false,
    allow_software: false,
    allowed_directories: []
  });

  const [isListeningHotkey, setIsListeningHotkey] = useState(false);
  const hotkeyRef = useRef(null);

  useEffect(() => {
    // Load config from backend
    fetch('http://127.0.0.1:8000/api/settings')
      .then(res => res.json())
      .then(data => {
        // Merge with defaults so we don't overwrite UI only fields if they don't exist yet
        setSettings(prev => ({...prev, ...data}));
      })
      .catch(err => {
        console.error('Failed to load settings:', err);
      });
  }, []);

  const saveSettings = (newSettings) => {
    setSettings(newSettings);
    fetch('http://localhost:8000/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(newSettings)
    }).catch(err => console.error('Failed to save settings:', err));
  };

  const handleWindowClick = (e) => {
    e.stopPropagation();
    if (isListeningHotkey) setIsListeningHotkey(false);
  };

  const handleClose = async () => {
    try {
      await getCurrentWindow().close();
    } catch (e) {
      console.error("Close failed:", e);
    }
  };

  const handleDrag = (e) => {
    // Only drag if we click the background wrapper, not the form elements
    if (e.target.closest('button, select, input, .bracket-container, .tab, .save-close-btn')) return;
    try {
      getCurrentWindow().startDragging();
    } catch (err) {
      console.error('Drag failed:', err);
    }
  };

  const updateSetting = (key, value) => {
    setSettings(prev => ({ ...prev, [key]: value }));
  };

  const handleSave = () => {
    fetch('http://127.0.0.1:8000/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings)
    }).catch(err => console.error('Failed to save settings:', err));
  };

  const handleHotkeyClick = (e) => {
    e.stopPropagation();
    setIsListeningHotkey(true);
  };
  const [microphones, setMicrophones] = useState([]);
  const [speakers, setSpeakers] = useState([]);

  useEffect(() => {
    const fetchMics = async () => {
      try {
        await navigator.mediaDevices.getUserMedia({ audio: true });
        const devices = await navigator.mediaDevices.enumerateDevices();
        const mics = devices.filter(device => device.kind === "audioinput");
        const outs = devices.filter(device => device.kind === "audiooutput");
        setMicrophones(mics);
        setSpeakers(outs);
      } catch (err) {
        console.error("Failed to load audio devices:", err);
      }
    };
    fetchMics();
  }, []);

  useEffect(() => {
    const listenKey = (e) => {
      if (isListeningHotkey) {
        e.preventDefault();
        let keyName = e.key.toUpperCase();
        if (keyName === ' ') keyName = 'SPACE';
        updateSetting('wakeup_hotkey', keyName);
        setIsListeningHotkey(false);
      }
    };
    
    if (isListeningHotkey) {
      window.addEventListener('keydown', listenKey);
    }
    return () => window.removeEventListener('keydown', listenKey);
  }, [isListeningHotkey, settings]);

  return (
    <div className="settings-overlay" onClick={handleClose} onMouseDown={handleDrag}>
      <div className="settings-wrapper" onClick={handleWindowClick}>
        <div className="settings-window">
          {/* SVG Frame for transparent background chamfered border */}
          <svg className="settings-frame-svg" viewBox="0 0 440 600" preserveAspectRatio="none">
            <path 
              d="M 30,0 L 410,0 L 440,30 L 440,570 L 410,600 L 30,600 L 0,570 L 0,30 Z" 
              fill="none" 
              stroke="var(--cyan)" 
              strokeWidth="2" 
              style={{ filter: 'drop-shadow(0 0 4px var(--cyan))' }}
            />
          </svg>

          <div className="settings-inner">
            <div className="settings-tabs">
              <div className="tab active">General</div>
              <div className="tab">Folders</div>
              <div className="tab">MCP</div>
            </div>

            <div className="settings-content">
              <div className="circuit-box">
                {/* Circuit border SVG overlay */}
                

                <div className="setting-row" style={{ marginTop: '5px' }}>
                  <span>Wakeup Hotkey</span>
                  <div className="bracket-container" onClick={handleHotkeyClick}>
                    <div className={`bracket-input ${isListeningHotkey ? 'listening' : ''}`}>
                      {isListeningHotkey ? 'Press Key...' : (settings.wakeup_hotkey || 'TAB')}
                    </div>
                  </div>
                </div>

                <div className="setting-row">
                  <span>Greeting Message</span>
                  <input 
                    type="checkbox" 
                    className="custom-checkbox" 
                    checked={settings.greeting_message !== false} 
                    onChange={e => updateSetting('greeting_message', e.target.checked)} 
                  />
                  <span className="ml-auto">Exit message</span>
                  <input 
                    type="checkbox" 
                    className="custom-checkbox" 
                    checked={settings.exit_message !== false} 
                    onChange={e => updateSetting('exit_message', e.target.checked)} 
                  />
                </div>

                <div className="setting-row">
                  <span>Select Microphone</span>
                  <div className="bracket-container">
                    <select 
                      className="bracket-select" 
                      value={settings.microphone || ''}
                      onChange={e => updateSetting('microphone', e.target.value)}
                    >
                      {microphones.length === 0 && <option value="">Loading Mics...</option>}
                      {microphones.map((mic, idx) => (
                        <option key={mic.deviceId || idx} value={mic.deviceId}>
                          {mic.label || `Microphone ${idx + 1}`}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="setting-row">
                  <span>Select Output Device</span>
                  <div className="bracket-container">
                    <select 
                      className="bracket-select" 
                      value={settings.output_device || ''}
                      onChange={e => updateSetting('output_device', e.target.value)}
                    >
                      {speakers.length === 0 && <option value="">Loading Speakers...</option>}
                      {speakers.map((spk, idx) => (
                        <option key={spk.deviceId || idx} value={spk.deviceId}>
                          {spk.label || `Speaker ${idx + 1}`}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="setting-row center">
                  <span>Confirm before exiting</span>
                  <input 
                    type="checkbox" 
                    className="custom-checkbox" 
                    checked={settings.confirm_exit !== false} 
                    onChange={e => updateSetting('confirm_exit', e.target.checked)} 
                  />
                </div>
              </div>

              <div className="permissions-section">
                <div className="permissions-divider">
                  <span>Permissions</span>
                </div>

                <div className="setting-row checkbox-container">
                  <span>Allow T.Y.N.A to make filesystem operations</span>
                  <input 
                    type="checkbox" 
                    className="custom-checkbox" 
                    checked={settings.allow_fs !== false} 
                    onChange={e => updateSetting('allow_fs', e.target.checked)} 
                  />
                </div>
                
                <div className="setting-row checkbox-container">
                  <span>Allow T.Y.N.A to system shutdown/restart</span>
                  <input 
                    type="checkbox" 
                    className="custom-checkbox" 
                    checked={!!settings.allow_power} 
                    onChange={e => updateSetting('allow_power', e.target.checked)} 
                  />
                </div>
                
                <div className="setting-row checkbox-container">
                  <span>Allow T.Y.N.A to run softwares on your PC</span>
                  <input 
                    type="checkbox" 
                    className="custom-checkbox" 
                    checked={!!settings.allow_software} 
                    onChange={e => updateSetting('allow_software', e.target.checked)} 
                  />
                </div>
              </div>

              <div className="setting-row center" style={{ marginTop: '10px', gap: '30px' }}>
                <button className="save-close-btn" onClick={handleSave}>
                  SAVE
                </button>
                <button className="save-close-btn" onClick={handleClose}>
                  CLOSE
                </button>
              </div>

            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
