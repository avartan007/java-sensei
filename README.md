# Java Sensei

An AI-powered local Java & Data Structures/Algorithms (DSA) learning studio built with **Flask**, **ChromaDB**, **Groq**, and **SM-2 spaced repetition**. Index any Java curriculum repository into a local vector store and practice adaptive exercises with mastery tracking.

## Features

- **Repository RAG Indexing** — clones and indexes Java source files into a persistent local **ChromaDB** collection (`java_code`).
- **AI Exercise Generation** — uses **Groq** LLMs to generate contextual Java & DSA challenges (e.g., fill-in-the-blank, concept drills) directly from indexed modules.
- **SM-2 Spaced Repetition** — tracks per-topic ease factor, review intervals (1–60 days), and due cards in `progress.json`.
- **Session & Streak Tracking** — resumes your last module, difficulty, and daily streak locally via `session.json`.
- **Zero-Build Web UI** — clean local web interface served directly by Flask at `http://localhost:5000`.

## Tech Stack

- **Backend**: Python 3, Flask, Flask-CORS
- **Vector Store**: ChromaDB (persistent local storage)
- **LLM**: Groq Python SDK
- **Frontend**: Single-page HTML/CSS/JavaScript (`index.html`)

## Quick Start

```bash
# 1. Configure your Groq API key
cp .env.example .env
# Edit .env and paste your GROQ_API_KEY from https://console.groq.com

# 2. Launch (installs dependencies and starts Flask on port 5000)
./start.sh
```

Or run manually in a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

Open **http://localhost:5000** in your browser.

## Configuration

| Variable | Required | Description |
| :--- | :---: | :--- |
| `GROQ_API_KEY` | Yes | API key from [console.groq.com](https://console.groq.com) |

## Project Structure

```text
java-sensei/
├── app.py              # Flask API, ChromaDB indexing, Groq prompts & SM-2 SRS
├── index.html          # Local web UI
├── requirements.txt    # Python dependencies
├── start.sh            # One-command setup & launcher
└── .env.example        # Environment variable template
```

*(Runtime folders `repo/`, `chroma_db/`, `.env`, and JSON state files are created locally on first run and excluded from Git.)*

## Non-Commercial & Privacy Notice

This is a free, non-commercial educational/portfolio project provided **as-is** under the MIT License. Independent educational tool. Java is a registered trademark of Oracle and/or its affiliates; not affiliated with Oracle. No third-party analytics, ad pixels, or tracking SDKs are included. For privacy, data-erasure (India DPDP), or copyright/takedown requests, please open an issue on this repository or refer to `SECURITY.md`.
