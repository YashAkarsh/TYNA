from google import genai

API_KEY="AIzaSyCWeevWjzzF6Nm2bpya7wzLGKy7sZ2iD4I"
client=genai.Client(api_key=API_KEY)

chat=client.chats.create(model="gemini-2.0-flash-lite")

while True:
    user=input("Chat with TYNA: ").lower()
    if user=='exit':
        break
    response=chat.send_message_stream(message=user)
    for chunk in response:
        print(chunk.text)