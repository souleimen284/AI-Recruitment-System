# Automated CV Filtering And Interview System

This project is a recruitment filtering demo that parses uploaded CVs, scores candidates against a job description, runs a chatbot interview, and produces recruiter-facing rankings with explainability and evaluation tools.

The system is designed for an academic or prototype presentation. It uses free/local components where possible and keeps the architecture simple enough to run on one machine.

## Main Features

- Upload and parse CVs in PDF or DOCX format.
- Extract structured candidate information from CV text.
- Score candidates using two approaches:
  - local semantic similarity with `sentence-transformers`
  - LLM reasoning with Groq/Llama 3.3 70B
- Rank candidates after the CV filtering stage.
- Run a dynamic chatbot interview for shortlisted candidates.
- Update final ranking after interview completion.
- Show recruiter dashboard metrics, final recommendations, bias audit, radar chart explanations, and CSV export.

## Tech Stack

- Backend: FastAPI
- Frontend demo: Streamlit
- Database: SQLite with SQLAlchemy
- LLM: Groq API using OpenAI-compatible client
- LLM model: `llama-3.3-70b-versatile`
- Fallback provider: OpenRouter (used automatically when Groq is rate-limited, down, or has no key)
- Embeddings: `sentence-transformers/all-MiniLM-L6-v2`
- PDF parsing: `pdfplumber`
- DOCX parsing: `python-docx`
- Chatbot orchestration: LangChain LCEL
- Explainability charts: Plotly

## Architecture

```text
Streamlit app
    |
    v
FastAPI backend
    |
    +-- CV parser
    |     +-- PDF/DOCX text extraction
    |     +-- LLM structured JSON extraction
    |
    +-- Scoring engine
    |     +-- semantic similarity score
    |     +-- LLM reasoning score
    |     +-- weighted CV filter score
    |
    +-- Interview bot
    |     +-- targeted questions
    |     +-- answer scoring
    |     +-- final chatbot report
    |
    +-- Evaluation module
          +-- bias audit
          +-- radar chart breakdown
          +-- synthetic precision/recall/F1 demo
```

## Folder Structure

```text
app.py                         # Main 4-page Streamlit demo
requirements.txt
.env.example

src/
  config.py                    # Settings read from .env
  llm.py                       # Groq client with automatic OpenRouter fallback
  api/main.py                  # Main FastAPI backend used by app.py
  parsers/cv_parser.py         # CV and job-description parsing
  scoring/scorer.py            # Semantic + LLM scoring engine
  chatbot/interview_bot.py     # LangChain chatbot interview module
  evaluation/explainer.py      # Bias audit, radar charts, metrics

data/
  uploads/                     # Uploaded CV files
  recruitment_api.db           # SQLite DB created at runtime

legacy/                        # Earlier prototype (app/ backend + streamlit_app.py), kept for reference
```

## Setup

Create and activate a virtual environment:

```bash
python -m venv .venv
.venv\Scripts\activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Create your environment file:

```bash
copy .env.example .env
```

Add your Groq key:

```env
GROQ_API_KEY=your_groq_api_key_here
OPENROUTER_API_KEY=your_openrouter_api_key_here
```

OpenRouter is optional. Groq is the primary provider. If no key is set at all, the
backend still starts and uses simple heuristic fallbacks (regex CV parsing, keyword
scoring, generic interview questions) so the demo does not crash.

Other optional settings (see `.env.example`): `PASS_THRESHOLD` (default 60),
`MAX_UPLOAD_MB` (default 10), `MAX_FOLLOW_UPS` (default 2), `API_DATABASE_URL`.

## Run The Project

Start the FastAPI backend:

```bash
uvicorn src.api.main:app --reload
```

Start the Streamlit demo in a second terminal:

```bash
streamlit run app.py
```

Use this API URL in the Streamlit sidebar:

```text
http://localhost:8000
```

Useful URLs:

- Streamlit app: `http://localhost:8501`
- API docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`

## Streamlit Pages

### 1. Job Setup

Create a job by entering:

- job title
- job description
- required skills

The app calls:

```text
POST /jobs
```

### 2. Upload & Filter CVs

Upload multiple PDF/DOCX CVs. The backend parses each CV, scores it, and returns the first ranking.

- A file that was already uploaded for the same job (same content) is skipped instead of being scored twice.
- Scanned/image-only or corrupted files are rejected with a clear message.
- The pass threshold can be changed on this page; candidates are re-classified without re-scoring.

The app calls:

```text
POST /jobs/{job_id}/candidates/upload
```

### 3. Chatbot Interview

Select a shortlisted candidate and start the chatbot interview. The bot generates targeted questions from the candidate CV and the job description.
It can ask at most `MAX_FOLLOW_UPS` follow-up questions per interview (never a follow-up to a follow-up), so interviews always end.
If an LLM call fails, the bot uses fallback questions / scores instead of crashing.

The app calls:

```text
POST /candidates/{candidate_id}/interview/start
POST /candidates/{candidate_id}/interview/{session_id}/answer
GET  /candidates/{candidate_id}/interview/{session_id}/report
```

### 4. Recruiter Dashboard

Shows:

- total CVs uploaded
- percentage passed after CV filter
- percentage advanced after chatbot interview
- ranking after CV filtering
- ranking after interview
- candidate details
- CSV export
- bias audit
- synthetic evaluation metrics
- radar chart explanation

The final ranking uses:

```text
GET /jobs/{job_id}/final-ranking
```

## How Scoring Works

### CV Filter Score

The CV filtering stage combines two signals.

Semantic similarity:

```text
CV raw text -> overlapping chunks of ~150 words -> one embedding per chunk
Job description -> embedding vector
score = mean cosine similarity of the 3 best-matching CV chunks
```

The embedding model only reads about 256 tokens, so embedding a whole CV at once
would ignore everything after the first page. Chunking lets every section count.

LLM reasoning:

The structured CV and job description are sent to Groq/Llama. The model evaluates the candidate on:

- technical skills
- experience
- education
- potential

The current scoring engine combines them as:

```text
weighted_score = 0.4 * semantic_score + 0.6 * llm_score
```

Scores in `src/scoring/scorer.py` are normalized to `0-100`. A candidate passes the CV filter when
`weighted_score >= pass_threshold` (default 60, configurable per job).

### Interview Score

After the chatbot interview finishes, the final report includes:

```text
final_chat_score: 0-100
recommendation: advance | hold | reject
```

The backend normalizes it:

```text
interview_score = final_chat_score / 100
```

Then computes the final ranking score:

```text
combined_final_score = 0.4 * cv_score + 0.6 * interview_score
```

This means the interview has more influence after the candidate reaches the shortlist.

## Why Groq

Groq was chosen because it provides very fast inference for Llama models using LPU hardware. For this project, Groq gives a practical free-tier way to use `llama-3.3-70b-versatile` without running a large model locally.

The project uses the OpenAI-compatible client pattern:

```python
from openai import OpenAI

groq_client = OpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)
```

## API Summary

```text
GET   /health
POST  /jobs
GET   /jobs
PATCH /jobs/{job_id}/threshold
POST  /jobs/{job_id}/candidates/upload
GET   /jobs/{job_id}/candidates
GET   /jobs/{job_id}/shortlist
GET   /jobs/{job_id}/final-ranking
GET   /jobs/{job_id}/bias-audit
GET   /evaluation/synthetic?threshold=50
POST /candidates/{candidate_id}/interview/start
POST /candidates/{candidate_id}/interview/{session_id}/answer
GET  /candidates/{candidate_id}/interview/{session_id}/report
GET  /candidates/{candidate_id}/explain
```

## Demo Job Description

You can use this for a presentation:

```text
Senior Python Developer, 3+ years FastAPI, experience with ML pipelines.
The role requires building production APIs, working with SQL databases,
integrating ML models, writing maintainable Python code, and collaborating
with data scientists to deploy reliable machine learning workflows.
```

Required skills:

```text
Python, FastAPI, SQL, ML pipelines, APIs, Docker
```

## Explainability And Ethics

The dashboard includes a bias audit and disclaimer. The bias audit is heuristic and should not be treated as proof of fairness or unfairness. It only flags possible anomalies for human review.

Important production concerns:

- recruiter oversight is required
- CV data contains personal information
- GDPR-style consent and deletion workflows are needed
- storage should be encrypted
- access should be authenticated
- decisions should be logged and auditable
- larger human-labeled datasets are needed for real accuracy claims

## Known Limitations

- SQLite is fine for a local demo, but production should use PostgreSQL.
- Uploaded files are stored locally.
- Real accuracy requires a larger labeled dataset.
- LLM output can vary, so human review remains necessary.
- New database columns are added automatically at startup; candidates uploaded before the
  duplicate check existed are not de-duplicated retroactively.
- The synthetic evaluation set has only 10 examples.

## Recommended Demo Flow

1. Start FastAPI.
2. Start Streamlit.
3. Create a job.
4. Upload one strong CV, one partial CV, and one weak CV.
5. Show the CV filter ranking.
6. Start an interview for a shortlisted candidate.
7. Answer the chatbot questions.
8. Show the final interview report.
9. Open the recruiter dashboard.
10. Compare:
    - after CV filter ranking
    - after interview ranking
11. Show the bias audit and radar chart.

## Notes

The main app to present is:

```bash
streamlit run app.py
```

The main backend to present is:

```bash
uvicorn src.api.main:app --reload
```
