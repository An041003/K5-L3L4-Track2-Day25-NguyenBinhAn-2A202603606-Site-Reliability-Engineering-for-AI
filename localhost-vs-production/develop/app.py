"""
❌ BASIC — Agent "Kiểu Localhost" (Anti-patterns)

Đây là cách KHÔNG NÊN làm. Dùng để so sánh với advanced/.
Hãy đếm bao nhiêu vấn đề bạn tìm được trong file này.
"""
import os

from fastapi import FastAPI
import uvicorn
from utils.mock_llm import ask

app = FastAPI(title="My Agent")

OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"
DATABASE_URL = "postgresql://admin:password123@localhost:5432/mydb"

DEBUG = True
MAX_TOKENS = 500


@app.get("/")
def home():
    return {"message": "Hello! Agent is running on my machine :)"}

# curl -X POST "http://localhost:8000/ask?question=Hello"
@app.post("/ask")
def ask_agent(question: str):
    print(f"[DEBUG] Got question: {question}")
    print(f"[DEBUG] Using key: {OPENAI_API_KEY}")  # ❌ log ra secret!

    response = ask(question)

    print(f"[DEBUG] Response: {response}")
    return {"answer": response}


if __name__ == "__main__":
    print("Starting agent on localhost:8000...")
    uvicorn.run(
        "app:app",
        host="localhost",   # ❌ chỉ chạy được trên local
        port=8000,          # ❌ cứng port
        reload=True         # ❌ debug reload trong production
    )
