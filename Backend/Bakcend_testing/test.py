import speech_recognition as sr


def listen():
    recognizer=sr.Recognizer()
    with sr.Microphone() as source:
        print('listening...')
        listener=recognizer.listen(source,phrase_time_limit=5,timeout=3)
    try:
        print('recognizing...')

        recognize=recognizer.recognize_google(listener,language='en-In')

    except Exception as e:
        print(e)
        return 'None'
    return recognize

if __name__=='__main__':
    user=listen()
    print(user)