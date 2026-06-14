import { useState, useEffect } from 'react';
import { WebviewWindow } from '@tauri-apps/api/webviewWindow';
import ArcUI from './components/ArcUI';

function App() {
  const [isWindowLocked, setIsWindowLocked] = useState(false);
  const [isSessionActive, setIsSessionActive] = useState(false);
  const [tynaClient, setTynaClient] = useState(null);

  useEffect(() => {
    // Disable right-click menu
    document.addEventListener('contextmenu', e => e.preventDefault());

    // Initialize Pipecat client if available globally
    if (window.TynaPipecatClient) {
      const client = new window.TynaPipecatClient({
        wsUrl: 'ws://localhost:8000/ws',
      });
      
      client.onConnected = async () => {
        console.log('[UI] Backend connected');
        await client.startMic();
      };
      
      client.onDisconnected = () => {
        console.log('[UI] Backend disconnected');
        setIsSessionActive(false);
      };
      
      client.onMicStarted = () => setIsSessionActive(true);
      client.onMicStopped = () => setIsSessionActive(false);
      
      client.onTranscription = (text) => console.log('[UI] You said:', text);
      client.onResponse = (text) => console.log('[UI] TYNA:', text);
      client.onError = (err) => console.error('[UI] Error:', err);

      // client.connect();
      setTynaClient(client);

      return () => {
        client.disconnect();
      };
    }
  }, []);

  // Handle transparent window dragging, only if not clicking buttons and not locked
  useEffect(() => {
    const handleDrag = (e) => {
      if (isWindowLocked) return;
      if (e.target.closest('.btn-group') || e.target.id === 'center-hit-area') return;
      try {
        if (window.__TAURI__ && window.__TAURI__.core) {
          window.__TAURI__.core.invoke('plugin:window|start_dragging');
        }
      } catch (err) {
        console.error('Drag failed:', err);
      }
    };
    document.addEventListener('mousedown', handleDrag);
    return () => document.removeEventListener('mousedown', handleDrag);
  }, [isWindowLocked]);

  const handleCenterClick = async () => {
    if (!tynaClient) return;

    if (!tynaClient.isConnected()) {
      tynaClient.connect();
      setTimeout(async () => {
        if (tynaClient.isConnected()) await tynaClient.startMic();
      }, 500);
      return;
    }

    if (tynaClient.isMicActive()) {
      tynaClient.stopMic();
    } else {
      await tynaClient.startMic();
    }
  };

  const toggleLock = () => {
    setIsWindowLocked(prev => !prev);
  };

  const handleExit = async (e) => {
    e.stopPropagation();
    if (tynaClient) {
      tynaClient.disconnect();
    }
    try {
      if (window.__TAURI__ && window.__TAURI__.window) {
        await window.__TAURI__.window.getCurrentWindow().close();
      }
    } catch (err) {
      console.error('Close failed:', err);
    }
  };

  return (
    <div id="container">
      <ArcUI 
        isWindowLocked={isWindowLocked}
        isSessionActive={isSessionActive}
        onCenterClick={handleCenterClick}
        onToggleLock={toggleLock}
        onExit={handleExit}
        onSettings={async () => {
          const settingsWin = await WebviewWindow.getByLabel('settings');
          if (settingsWin) {
            await settingsWin.show();
            await settingsWin.setFocus();
          } else {
            new WebviewWindow('settings', {
              url: 'index.html?settings=true',
              title: 'Settings',
              width: 500,
              height: 650,
              transparent: true,
              decorations: false,
              resizable: false,
              alwaysOnTop: true,
              shadow: false,
            });
          }
        }}
      />
    </div>
  );
}

export default App;
