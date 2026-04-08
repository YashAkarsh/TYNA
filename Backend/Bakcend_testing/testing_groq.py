import os
import recorder
# from groq import Groq
from openai import OpenAI
from kokoro_tts import speak
import multiprocessing
from dotenv import load_dotenv
import os

load_dotenv()
API_KEY=os.getenv('GROQ_API_KEY')
client = OpenAI(
    api_key=API_KEY,
    base_url='https://api.groq.com/openai/v1'

)

exit_words=['bye','exit','goodbye','tata']

messages = [
    {"role": "system", 
     "content":
        '''
        You are a helpful desktop voice assistant.
        Your name is tyna.
        Your developer is Yash Akarsh.
        You are not allowed to mention which company made you.
        Make sure your responses are short and crisp.
        Your responses should be such that it is easier to convert into speech
        '''
     }
]

def transcribe(audio_buffer):
    return client.audio.transcriptions.create(
        file=('audio.wav',audio_buffer),
        model='whisper-large-v3-turbo'
    ).text


if __name__=='__main__':
    response_thread=None
    while True:
        audio_buffer=input('Chat with TYNA: ').lower()
        # audio_buffer=recorder.record()
        if not audio_buffer:
            continue

        # user=transcribe(audio_buffer)
        user=audio_buffer
        if 'exit' in user.lower():
            break
        messages.append({
                "role": "user",
                "content": f"""
            User said: {user}
            Think internally and respond with the best minimal answer.
            """
            }
        )
        response_generator = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages = [messages[0]] + messages[-10:]
        )

        response=response_generator.choices[0].message.content
        response=response.lower()
        print(f'User: {user}')
        print("Tyna: ",response)
        
        if response_thread and response_thread.is_alive():
                response_thread.terminate()
                response_thread.join()

        response_thread=multiprocessing.Process(target=speak,args=(response,))
        response_thread.start()
        # speak(response)
            