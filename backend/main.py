import os
import logging
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

# Load env from project root
env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(env_path)

from routers import document, compare

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("pactpilot")

app = FastAPI(title="PactPilot API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(document.router, prefix="/api")
app.include_router(compare.router, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok"}
