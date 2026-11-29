
import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

BASE_URL = os.getenv("DOCGEN_SRS_BASE_URL")
API_KEY = os.getenv("DOCGEN_SRS_API_KEY")
MODEL = os.getenv("DOCGEN_SRS_MODEL")

if not all([BASE_URL, API_KEY, MODEL]):
    raise ValueError("Missing API configuration in .env")

client = OpenAI(
    base_url=BASE_URL,
    api_key=API_KEY,
    timeout=180.0,
)

try:
    print(f"Testing model: {MODEL}")
    print("Sending request...")

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": "You are a helpful AI assistant."
            },
            {
                "role": "user",
                "content": "Hello! Introduce yourself briefly."
            }
        ],
        max_tokens=512,
        extra_body={"reasoning": False}
    )

    answer = response.choices[0].message.content

    if not answer or not answer.strip():
        raise RuntimeError("Model returned an empty response")

    print("\nSUCCESS! Model is working.")
    print("-" * 50)
    print("Model:", response.model)
    print("Response:", answer)
    print("-" * 50)

    if response.usage:
        print("Prompt tokens:", response.usage.prompt_tokens)
        print("Completion tokens:", response.usage.completion_tokens)
        print("Total tokens:", response.usage.total_tokens)

except Exception as e:
    print("\nAPI TEST FAILED!")
    print("Error type:", type(e).__name__)
    print("Error:", str(e))

