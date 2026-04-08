from openai import OpenAI
import os
from dotenv import load_dotenv

load_dotenv()
API_KEY=os.getenv("GROQ_API_KEY")
PRIMARY_MODEL='llama-3.3-70b-versatile'
FALLBACK_MODEL='llama-3.1-8b-instant'

client=OpenAI(
    api_key=API_KEY,
    base_url='https://api.groq.com/openai/v1'
)



async def respond(prompt):
    response= client.chat.completions.create(
        model=PRIMARY_MODEL,
        messages=[{
            "role": "system", 
            "content":
                '''
                You are a helpful desktop voice assistant.
                Your name is tyna.
                Your developer is Yash Akarsh.
                You are not allowed to mention which company made you.
                Make sure your responses are short and crisp.
                Your responses should be such that it is easier to convert into speech
                '''
                },
     
            {
                "role": "user",
                "content": f"""
                    User said: {prompt}
                    Think internally and respond with the best minimal answer.
                    """
            
            }
        ]
    )
    return response.choices[0].message.content

if __name__=='__main__':
    # respond('hi')
    print(respond('hi'))
