import warnings
from kokoro import KPipeline
import numpy as np
import torch
import sounddevice as sd

warnings.filterwarnings('ignore')

# Init once outside the function so it's not rebuilt on every call
device = "cuda" if torch.cuda.is_available() else "cpu"
pipeline = KPipeline(lang_code='a', device=device, repo_id='hexgrad/Kokoro-82M')

def speak(text: str, voice: str = "am_michael"):
    with sd.OutputStream(samplerate=24000, channels=1, dtype='float32') as stream:
        for result in pipeline(text, voice=voice):
            audio_chunk = result.audio if hasattr(result, 'audio') else result[0]

            if isinstance(audio_chunk, torch.Tensor):
                audio_chunk = audio_chunk.cpu().numpy()

            if audio_chunk.ndim > 1:
                audio_chunk = audio_chunk.flatten()

            stream.write(audio_chunk)