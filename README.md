# PactPilot — AI Contract Analysis & Comparison

An AI-powered web app for analyzing and comparing contracts with plain-language summaries, clause extraction, risk insights, grounded Q&A with citations, and strategic question generation.

## Tech Stack

- **Frontend**: Next.js 16 (App Router) + TypeScript + Tailwind CSS + shadcn/ui
- **Backend**: FastAPI (Python) + Pydantic
- **Vector Store**: ChromaDB (local persistent)
- **LLM**: Gemini Flash 3 Preview (via `google-generativeai`)
- **Embeddings**: Gemini Embeddings
- **OCR**: Datalab.to API
- **Speech-to-Text**: Groq Whisper API

## Quick Start

### 1. Environment Variables

Copy the example env file and add your API keys:

```bash
cp .env.example .env
# Edit .env with your actual keys
```

### 2. Backend Setup

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) in your browser.

## Features

### Analyse Contract
- Upload PDF, DOCX, or image files
- AI-generated summary with plain-language explanations
- Document facts extraction
- Actionable suggestions with priority levels
- Key clauses table (present/missing)
- Risk & compliance insights
- Financial & commercial highlights
- Obligations & responsibilities
- Timeline & milestones
- Clause-by-clause annotation view (highlights + REMARK/RISK/SUGGESTION cards)

### Compare Contracts
- Upload baseline and new contract
- Executive summary with deviation metrics
- Non-compliant articles table
- Red flag clauses
- Final recommendations
- Clause-by-clause comparison annotations (DIFFERENCE/RISK/SUGGESTION cards)

### Q&A
- Ask typed or voice questions about your contract
- Grounded answers with source citations (page + clause references)
- Confidence indicators
- Follow-up question suggestions

### Strategic Questions
- AI-generated negotiation questions
- Section-specific guidance
- "What to look for" advice

## Architecture

```
amd/
├── .env                    # API keys (gitignored)
├── .env.example            # Template
├── backend/
│   ├── main.py             # FastAPI app
│   ├── requirements.txt
│   ├── routers/
│   │   ├── document.py     # Upload, analyse, Q&A, STT endpoints
│   │   └── compare.py      # Comparison endpoints
│   ├── services/
│   │   ├── parsers.py      # PDF/DOCX/OCR text extraction
│   │   ├── ai_service.py   # Gemini LLM integration
│   │   ├── vector_store.py # ChromaDB + Gemini embeddings
│   │   └── audio_service.py# Groq STT integration
│   └── data/               # Persistent storage
└── frontend/
    ├── src/
    │   ├── app/
    │   │   ├── layout.tsx
    │   │   ├── page.tsx
    │   │   └── globals.css
    │   ├── components/
    │   │   ├── Header.tsx
    │   │   ├── AnalyseTab.tsx
    │   │   ├── CompareTab.tsx
    │   │   ├── UploadZone.tsx
    │   │   ├── AnalysisOverview.tsx
    │   │   ├── AnnotationView.tsx
    │   │   ├── ComparisonOverview.tsx
    │   │   ├── RightRail.tsx
    │   │   └── modals/
    │   │       ├── AskQuestionModal.tsx
    │   │       └── StrategicQuestionsModal.tsx
    │   └── lib/
    │       ├── api.ts
    │       └── utils.ts
    └── package.json
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/upload` | Upload document |
| POST | `/api/analyse/{id}` | Run AI analysis |
| GET | `/api/document/{id}/summary` | Get analysis results |
| GET | `/api/document/{id}/clauses` | Get clause data + pages |
| POST | `/api/document/{id}/ask` | Ask a question (RAG) |
| POST | `/api/document/{id}/strategic-questions` | Generate questions |
| POST | `/api/speech/transcribe` | Transcribe audio (Groq) |
| POST | `/api/compare` | Compare two contracts |
| GET | `/api/compare/{id}/overview` | Get comparison overview |
| GET | `/api/compare/{id}/annotations` | Get comparison annotations |
| DELETE | `/api/document/{id}` | Delete document |

## Safety

- All results include "This is not legal advice" disclaimer
- Q&A answers are grounded only in retrieved document chunks
- Source citations included with every answer
- High-risk flags for severe issues (unlimited liability, missing termination, etc.)
- PII-safe logging
