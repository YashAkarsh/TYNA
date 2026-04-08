/**
 * ┌──────────────────────────────────────────────────────────────────────────────┐
 * │  pipecat-client.js — TYNA ↔ Pipecat WebSocket voice client                 │
 * │                                                                            │
 * │  Handles:                                                                  │
 * │    • Protobuf encoding / decoding (matches pipecat frames.proto)           │
 * │    • Microphone capture → 16-bit PCM 16 kHz mono → protobuf AudioRawFrame │
 * │    • TTS playback ← protobuf AudioRawFrame (Kokoro 24 kHz)                │
 * │    • Event callbacks for UI integration                                    │
 * └──────────────────────────────────────────────────────────────────────────────┘
 */

// ═══════════════════════════════════════════════════════════════════════════════
// SECTION 1 — Minimal Protobuf Codec (matching pipecat frames.proto)
// ═══════════════════════════════════════════════════════════════════════════════
//
// frames.proto:
//   message Frame {
//     oneof frame {
//       TextFrame text = 1;           // field tag 1, wire type 2 (LEN)
//       AudioRawFrame audio = 2;      // field tag 2, wire type 2 (LEN)
//       TranscriptionFrame transcription = 3;
//       MessageFrame message = 4;
//     }
//   }
//
//   message AudioRawFrame {
//     uint64 id = 1; string name = 2; bytes audio = 3;
//     uint32 sample_rate = 4; uint32 num_channels = 5; optional uint64 pts = 6;
//   }
//
//   message TextFrame       { uint64 id = 1; string name = 2; string text = 3; }
//   message TranscriptionFrame { uint64 id = 1; string name = 2; string text = 3;
//                                string user_id = 4; string timestamp = 5; }

const PipecatProto = (() => {
  // ── Varint helpers ──────────────────────────────────────────────────────────
  function encodeVarint(value) {
    const bytes = [];
    value = Number(value);
    while (value > 0x7f) {
      bytes.push((value & 0x7f) | 0x80);
      value >>>= 7;
    }
    bytes.push(value & 0x7f);
    return bytes;
  }

  function decodeVarint(buf, offset) {
    let result = 0;
    let shift = 0;
    let pos = offset;
    while (pos < buf.length) {
      const b = buf[pos];
      result |= (b & 0x7f) << shift;
      pos++;
      if ((b & 0x80) === 0) break;
      shift += 7;
      if (shift > 35) throw new Error("Varint too long");
    }
    return { value: result >>> 0, bytesRead: pos - offset };
  }

  // ── Tag helpers ─────────────────────────────────────────────────────────────
  function makeTag(fieldNumber, wireType) {
    return encodeVarint((fieldNumber << 3) | wireType);
  }

  // ── Encode a length-delimited field ─────────────────────────────────────────
  function encodeLenDelim(fieldNumber, data) {
    // data is Uint8Array
    return [...makeTag(fieldNumber, 2), ...encodeVarint(data.length), ...data];
  }

  function encodeVarintField(fieldNumber, value) {
    if (value === 0) return [];
    return [...makeTag(fieldNumber, 0), ...encodeVarint(value)];
  }

  function encodeStringField(fieldNumber, str) {
    if (!str) return [];
    const encoded = new TextEncoder().encode(str);
    return encodeLenDelim(fieldNumber, encoded);
  }

  function encodeBytesField(fieldNumber, data) {
    if (!data || data.length === 0) return [];
    return encodeLenDelim(fieldNumber, data instanceof Uint8Array ? data : new Uint8Array(data));
  }

  // ── Encode AudioRawFrame ────────────────────────────────────────────────────
  function encodeAudioRawFrame(audioBytes, sampleRate, numChannels) {
    const inner = [
      // skip id (field 1) and name (field 2) — server doesn't need them
      ...encodeBytesField(3, audioBytes),       // audio
      ...encodeVarintField(4, sampleRate),       // sample_rate
      ...encodeVarintField(5, numChannels),      // num_channels
    ];
    const innerBytes = new Uint8Array(inner);
    // Wrap in Frame.audio (field 2)
    const frame = encodeLenDelim(2, innerBytes);
    return new Uint8Array(frame);
  }

  // ── Decode helpers ──────────────────────────────────────────────────────────
  function decodeFields(buf, start, end) {
    const fields = {};
    let pos = start;
    while (pos < end) {
      const tagResult = decodeVarint(buf, pos);
      pos += tagResult.bytesRead;
      const fieldNumber = tagResult.value >>> 3;
      const wireType = tagResult.value & 0x07;

      if (wireType === 0) {
        // varint
        const valResult = decodeVarint(buf, pos);
        pos += valResult.bytesRead;
        fields[fieldNumber] = { type: "varint", value: valResult.value };
      } else if (wireType === 2) {
        // length-delimited
        const lenResult = decodeVarint(buf, pos);
        pos += lenResult.bytesRead;
        const data = buf.slice(pos, pos + lenResult.value);
        pos += lenResult.value;
        fields[fieldNumber] = { type: "bytes", value: data };
      } else if (wireType === 5) {
        // 32-bit fixed
        const data = buf.slice(pos, pos + 4);
        pos += 4;
        fields[fieldNumber] = { type: "fixed32", value: data };
      } else if (wireType === 1) {
        // 64-bit fixed
        const data = buf.slice(pos, pos + 8);
        pos += 8;
        fields[fieldNumber] = { type: "fixed64", value: data };
      } else {
        break; // unknown wire type
      }
    }
    return fields;
  }

  function bytesToString(bytes) {
    return new TextDecoder().decode(bytes);
  }

  // ── Decode a Frame ──────────────────────────────────────────────────────────
  function decodeFrame(buffer) {
    const buf = new Uint8Array(buffer);
    const outerFields = decodeFields(buf, 0, buf.length);

    // Frame.text = field 1
    if (outerFields[1] && outerFields[1].type === "bytes") {
      const inner = decodeFields(outerFields[1].value, 0, outerFields[1].value.length);
      return {
        type: "text",
        text: inner[3] ? bytesToString(inner[3].value) : "",
      };
    }

    // Frame.audio = field 2
    if (outerFields[2] && outerFields[2].type === "bytes") {
      const inner = decodeFields(outerFields[2].value, 0, outerFields[2].value.length);
      return {
        type: "audio",
        audio: inner[3] ? inner[3].value : new Uint8Array(0),
        sampleRate: inner[4] ? inner[4].value : 24000,
        numChannels: inner[5] ? inner[5].value : 1,
      };
    }

    // Frame.transcription = field 3
    if (outerFields[3] && outerFields[3].type === "bytes") {
      const inner = decodeFields(outerFields[3].value, 0, outerFields[3].value.length);
      return {
        type: "transcription",
        text: inner[3] ? bytesToString(inner[3].value) : "",
        userId: inner[4] ? bytesToString(inner[4].value) : "",
        timestamp: inner[5] ? bytesToString(inner[5].value) : "",
      };
    }

    // Frame.message = field 4
    if (outerFields[4] && outerFields[4].type === "bytes") {
      const inner = decodeFields(outerFields[4].value, 0, outerFields[4].value.length);
      const dataStr = inner[1] ? bytesToString(inner[1].value) : "{}";
      try {
        return { type: "message", data: JSON.parse(dataStr) };
      } catch {
        return { type: "message", data: dataStr };
      }
    }

    return null;
  }

  return { encodeAudioRawFrame, decodeFrame };
})();


// ═══════════════════════════════════════════════════════════════════════════════
// SECTION 2 — TynaPipecatClient
// ═══════════════════════════════════════════════════════════════════════════════

class TynaPipecatClient {
  constructor(options = {}) {
    this._wsUrl = options.wsUrl || "ws://localhost:8000/ws";
    this._ws = null;
    this._micStream = null;
    this._micProcessor = null;
    this._micSource = null;
    this._audioCtx = null;
    this._playbackCtx = null;
    this._isMicActive = false;
    this._connected = false;

    // Audio playback (gapless scheduling)
    this._nextPlayTime = 0;
    this._playbackEndTimer = null;
    this._isPlaying = false;

    // Callbacks — override these from UI code
    this.onConnected = null;
    this.onDisconnected = null;
    this.onTranscription = null;   // (text) => {}
    this.onResponse = null;        // (text) => {}
    this.onAudioPlaying = null;    // () => {}
    this.onAudioStopped = null;    // () => {}
    this.onError = null;           // (error) => {}
    this.onMicStarted = null;      // () => {}
    this.onMicStopped = null;      // () => {}
  }

  // ── Connection ────────────────────────────────────────────────────────────
  connect() {
    if (this._ws && this._ws.readyState <= WebSocket.OPEN) return;

    try {
      this._ws = new WebSocket(this._wsUrl);
      this._ws.binaryType = "arraybuffer";
    } catch (e) {
      this._fireError(`WebSocket creation failed: ${e.message}`);
      return;
    }

    this._ws.onopen = () => {
      this._connected = true;
      console.log("[TYNA] WebSocket connected");
      if (this.onConnected) this.onConnected();
    };

    this._ws.onclose = (e) => {
      this._connected = false;
      this._stopMicInternal();
      console.log(`[TYNA] WebSocket closed (code ${e.code})`);
      if (this.onDisconnected) this.onDisconnected(e.code);
    };

    this._ws.onerror = () => {
      this._fireError("WebSocket error — is the backend running?");
    };

    this._ws.onmessage = (event) => {
      this._handleMessage(event.data);
    };
  }

  disconnect() {
    this._stopMicInternal();
    if (this._ws) {
      this._ws.close();
      this._ws = null;
    }
    this._connected = false;
  }

  isConnected() {
    return this._connected && this._ws && this._ws.readyState === WebSocket.OPEN;
  }

  // ── Microphone ────────────────────────────────────────────────────────────
  async startMic() {
    if (this._isMicActive) return;
    if (!this.isConnected()) {
      this._fireError("Cannot start mic — not connected");
      return;
    }

    try {
      // Create audio context at 16kHz for Pipecat STT
      if (!this._audioCtx || this._audioCtx.state === "closed") {
        this._audioCtx = new AudioContext({ sampleRate: 16000 });
      }
      if (this._audioCtx.state === "suspended") {
        await this._audioCtx.resume();
      }

      this._micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });

      this._micSource = this._audioCtx.createMediaStreamSource(this._micStream);

      // Use ScriptProcessorNode (widely supported, simpler than AudioWorklet for Tauri)
      // Buffer size 4096 → ~256ms chunks at 16kHz
      this._micProcessor = this._audioCtx.createScriptProcessor(4096, 1, 1);
      this._micProcessor.onaudioprocess = (e) => {
        if (!this._isMicActive || !this.isConnected()) return;

        const float32 = e.inputBuffer.getChannelData(0);
        // Convert float32 [-1,1] → int16
        const int16 = new Int16Array(float32.length);
        for (let i = 0; i < float32.length; i++) {
          const s = Math.max(-1, Math.min(1, float32[i]));
          int16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }

        // Wrap in protobuf AudioRawFrame and send
        const pcmBytes = new Uint8Array(int16.buffer);
        const frame = PipecatProto.encodeAudioRawFrame(pcmBytes, 16000, 1);
        this._ws.send(frame);
      };

      this._micSource.connect(this._micProcessor);
      this._micProcessor.connect(this._audioCtx.destination);

      this._isMicActive = true;
      console.log("[TYNA] Mic started");
      if (this.onMicStarted) this.onMicStarted();
    } catch (e) {
      this._fireError(`Microphone error: ${e.message}`);
    }
  }

  stopMic() {
    this._stopMicInternal();
    if (this.onMicStopped) this.onMicStopped();
  }

  isMicActive() {
    return this._isMicActive;
  }

  _stopMicInternal() {
    this._isMicActive = false;
    if (this._micProcessor) {
      this._micProcessor.disconnect();
      this._micProcessor.onaudioprocess = null;
      this._micProcessor = null;
    }
    if (this._micSource) {
      this._micSource.disconnect();
      this._micSource = null;
    }
    if (this._micStream) {
      this._micStream.getTracks().forEach((t) => t.stop());
      this._micStream = null;
    }
  }

  // ── Incoming message handling ─────────────────────────────────────────────
  _handleMessage(data) {
    if (!(data instanceof ArrayBuffer)) return;

    const frame = PipecatProto.decodeFrame(data);
    if (!frame) return;

    switch (frame.type) {
      case "audio":
        this._enqueueAudio(frame);
        break;
      case "transcription":
        console.log(`[TYNA] Transcription: ${frame.text}`);
        if (this.onTranscription) this.onTranscription(frame.text);
        break;
      case "text":
        console.log(`[TYNA] Response: ${frame.text}`);
        if (this.onResponse) this.onResponse(frame.text);
        break;
      case "message":
        console.log("[TYNA] Message:", frame.data);
        break;
    }
  }

  // ── Audio playback (gapless, time-scheduled) ─────────────────────────────
  _ensurePlaybackCtx(sampleRate) {
    if (!this._playbackCtx || this._playbackCtx.state === "closed") {
      this._playbackCtx = new AudioContext({ sampleRate });
      this._nextPlayTime = 0;
    }
    if (this._playbackCtx.state === "suspended") {
      this._playbackCtx.resume();
    }
  }

  _enqueueAudio(frame) {
    const sampleRate = frame.sampleRate || 24000;

    try {
      this._ensurePlaybackCtx(sampleRate);
      const ctx = this._playbackCtx;

      // Decode 16-bit PCM → float32
      const pcm16 = new Int16Array(
        frame.audio.buffer,
        frame.audio.byteOffset,
        frame.audio.byteLength / 2
      );
      const floats = new Float32Array(pcm16.length);
      for (let i = 0; i < pcm16.length; i++) {
        floats[i] = pcm16[i] / 32768;
      }

      const audioBuffer = ctx.createBuffer(1, floats.length, sampleRate);
      audioBuffer.getChannelData(0).set(floats);

      // Schedule at the exact end of the previous chunk (gapless)
      const now = ctx.currentTime;
      if (this._nextPlayTime < now) {
        this._nextPlayTime = now;
      }

      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(ctx.destination);
      source.start(this._nextPlayTime);
      this._nextPlayTime += audioBuffer.duration;

      // Track playing state
      if (!this._isPlaying) {
        this._isPlaying = true;
        if (this.onAudioPlaying) this.onAudioPlaying();
      }

      // Schedule a check for when this chunk ends
      clearTimeout(this._playbackEndTimer);
      const endTime = this._nextPlayTime;
      const waitMs = (endTime - now) * 1000 + 80; // small buffer
      this._playbackEndTimer = setTimeout(() => {
        this._isPlaying = false;
        if (this.onAudioStopped) this.onAudioStopped();
      }, waitMs);
    } catch (e) {
      console.error("[TYNA] Playback error:", e);
    }
  }

  // ── Helpers ───────────────────────────────────────────────────────────────
  _fireError(msg) {
    console.error(`[TYNA] ${msg}`);
    if (this.onError) this.onError(msg);
  }
}

// Export for non-module usage
window.TynaPipecatClient = TynaPipecatClient;
