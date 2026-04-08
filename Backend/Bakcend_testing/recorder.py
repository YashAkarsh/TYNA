import sounddevice as sd
import numpy as np
import io
from scipy.io.wavfile import write
import time
import os

# 🎯 CONFIG
SAMPLE_RATE = 16000
CHUNK_SIZE = 1024
SILENCE_THRESHOLD = 0.015
SILENCE_CHUNKS = 20
MIN_SPEECH_CHUNKS = 3

DEBUG_DIR = "recordings"
os.makedirs(DEBUG_DIR, exist_ok=True)


def is_speech(chunk):
    return np.abs(chunk).mean() > SILENCE_THRESHOLD


def record():
    print("👂 Waiting for speech...")

    stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1)
    stream.start()

    buffer = []
    recording = False
    silence_counter = 0
    speech_chunks = 0

    while True:
        chunk, _ = stream.read(CHUNK_SIZE)

        if is_speech(chunk):
            if not recording:
                print("🟢 Started speaking")
                recording = True

            buffer.append(chunk)
            silence_counter = 0
            speech_chunks += 1

        elif recording:
            buffer.append(chunk)
            silence_counter += 1

            if silence_counter >= SILENCE_CHUNKS and speech_chunks >= MIN_SPEECH_CHUNKS:
                print("⛔ Speech ended")
                break

    stream.stop()
    stream.close()

    if not buffer:
        return None

    audio = np.concatenate(buffer)

    # # 💾 Save debug
    # filename = os.path.join(DEBUG_DIR, f"rec_{int(time.time())}.wav")
    # write(filename, SAMPLE_RATE, audio)
    # print(f"💾 Saved: {filename}")

    # 📦 Convert to buffer
    wav_buffer = io.BytesIO()
    write(wav_buffer, SAMPLE_RATE, audio)
    wav_buffer.seek(0)

    return wav_buffer