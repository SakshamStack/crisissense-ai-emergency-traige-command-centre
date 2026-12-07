from dotenv import load_dotenv
load_dotenv()

import os
from google import genai

key = os.getenv("GEMINI_API_KEY")
print("Key loaded:", bool(key))

c = genai.Client(api_key=key)
print(c.models.generate_content(model="gemini-3.5-flash-lite", contents="say ok").text)