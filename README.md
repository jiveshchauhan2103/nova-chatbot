# Nova - AI chatbot with web search and memory

A small full-stack chatbot built with Flask, SQLite and the Gemini API.

## Features
- Chat UI with Markdown, dark/light theme and typing indicator
- Short-term memory: recent messages are sent with every request
- Long-term memory: durable facts about the user are saved in SQLite and loaded into each new chat
- Memory panel to view, delete or clear everything Nova remembers
- Optional web search (DuckDuckGo, no key needed) with clickable sources
- API key stays on the server and is never committed

## Run locally
```bash
git clone <your-repo-url> && cd nova
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then paste your free key from https://aistudio.google.com/apikey
python app.py               # open http://127.0.0.1:5000
```

## Deploy (free)
Host the whole app on Render: New Web Service, build command `pip install -r requirements.txt`,
start command `gunicorn app:app`, and add `GEMINI_API_KEY` under Environment.
Note: free hosts may reset the SQLite file on restart; use a persistent disk or Postgres for permanent memory.

## Project layout
- `app.py` - API routes, Gemini call, search, memory logic (CORS enabled for GitHub Pages)
- `templates/index.html` - chat interface
- `.env.example` - environment variable template
