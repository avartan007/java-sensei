import os
import json
import re
import subprocess
import hashlib
from pathlib import Path
from datetime import date, datetime, timedelta
from flask import Flask, request, jsonify, send_from_directory, Response
from flask_cors import CORS
import chromadb
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

# ── paths ─────────────────────────────────────────────────────────────────────
BASE_DIR      = Path(__file__).parent
REPO_DIR      = BASE_DIR / "repo"
DB_DIR        = BASE_DIR / "chroma_db"
STATE_FILE    = BASE_DIR / "system_state.json"
PROGRESS_FILE = BASE_DIR / "progress.json"
SESSION_FILE  = BASE_DIR / "session.json"

app = Flask(__name__)
CORS(app, origins=os.getenv("ALLOWED_ORIGINS", "http://localhost:5000,http://127.0.0.1:5000").split(","))

@app.after_request
def _sec_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return resp


@app.route("/health")
def health_check():
    return jsonify({"status": "ok", "service": "java-sensei"})


@app.route("/robots.txt")
def robots_txt():
    body = (
        "User-agent: *\nAllow: /\nDisallow: /api/\n\n"
        "User-agent: GPTBot\nDisallow: /\n\n"
        "User-agent: ClaudeBot\nDisallow: /\n\n"
        "User-agent: Google-Extended\nDisallow: /\n"
    )
    return Response(body, mimetype="text/plain")

chroma_client = chromadb.PersistentClient(path=str(DB_DIR))
collection    = chroma_client.get_or_create_collection("java_code")
ai            = Groq()

# ── json helpers ──────────────────────────────────────────────────────────────

def load_json(path: Path, default):
    try:
        return json.loads(path.read_text()) if path.exists() else default
    except Exception:
        return default

def save_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2))

def get_system_state():
    return load_json(STATE_FILE, {
        "repo_url": None, "repo_cloned": False, "indexed": False,
        "indexed_count": 0, "modules": [], "last_indexed": None,
    })

def get_progress():
    return load_json(PROGRESS_FILE, {})

def get_session():
    return load_json(SESSION_FILE, {
        "last_module": "", "last_mode": "fill_blank", "last_difficulty": "medium",
        "current_task": None, "streak_today": 0, "last_session_date": None,
    })

# ── SRS (SM-2) ────────────────────────────────────────────────────────────────

def srs_update(entry: dict, score: int) -> dict:
    today = date.today().isoformat()
    entry.setdefault("attempts", 0)
    entry.setdefault("scores", [])
    entry.setdefault("interval_days", 1)
    entry.setdefault("ease_factor", 2.5)
    entry.setdefault("last_reviewed", today)
    entry.setdefault("next_review", today)

    entry["attempts"] += 1
    entry["scores"].append(score)
    entry["last_reviewed"] = today

    q = score / 100 * 5
    if q >= 3:
        n = entry["attempts"]
        if n == 1:
            entry["interval_days"] = 1
        elif n == 2:
            entry["interval_days"] = 3
        else:
            entry["interval_days"] = round(entry["interval_days"] * entry["ease_factor"])
        entry["ease_factor"] = max(1.3, entry["ease_factor"] + 0.1 - (5-q)*(0.08+(5-q)*0.02))
    else:
        entry["interval_days"] = 1
        entry["ease_factor"]   = max(1.3, entry["ease_factor"] - 0.2)

    entry["interval_days"] = min(entry["interval_days"], 60)
    entry["next_review"] = (date.today() + timedelta(days=entry["interval_days"])).isoformat()
    return entry

def is_due(entry: dict) -> bool:
    nr = entry.get("next_review")
    return (not nr) or (date.fromisoformat(nr) <= date.today())

def avg_score(prog: dict) -> int:
    scores = [e["scores"][-1] for e in prog.values() if e.get("scores")]
    return round(sum(scores)/len(scores)) if scores else 0

# ── java chunker ──────────────────────────────────────────────────────────────

def chunk_java_file(filepath: Path):
    source = filepath.read_text(errors="ignore")
    method_re = re.compile(
        r"((?:@\w+\s*)*"
        r"(?:public|private|protected)?\s*(?:static\s*)?(?:final\s*)?"
        r"(?:\w+(?:<[^>]+>)?)\s+\w+\s*\([^)]*\)\s*(?:throws\s+[\w,\s]+)?\s*"
        r"\{[^{}]*(?:\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}[^{}]*)*\})",
        re.DOTALL,
    )
    chunks = [{"type": "method", "code": m.group(1).strip()}
              for m in method_re.finditer(source) if 40 < len(m.group(1).strip()) < 8000]
    if not chunks:
        chunks = [{"type": "full_file", "code": source[:6000]}]
    return chunks

def index_repo():
    java_files = [f for f in REPO_DIR.rglob("*.java") if f.is_file()]
    modules = set()
    indexed = 0

    ids, docs, metas = [], [], []

    for jf in java_files:
        parts  = jf.relative_to(REPO_DIR).parts
        module = parts[0] if len(parts) > 1 else "general"
        modules.add(module)
        for i, chunk in enumerate(chunk_java_file(jf)):
            uid = hashlib.md5(f"{jf}:{i}".encode()).hexdigest()
            ids.append(uid)
            docs.append(chunk["code"])
            metas.append({"module": module, "filename": jf.name,
                          "filepath": str(jf), "chunk_type": chunk["type"]})
            
            if len(ids) >= 100:
                collection.upsert(ids=ids, documents=docs, metadatas=metas)
                ids, docs, metas = [], [], []
        indexed += 1

    if ids:
        collection.upsert(ids=ids, documents=docs, metadatas=metas)

    return indexed, sorted(modules)

# ── routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def serve_index():
    return send_from_directory(str(BASE_DIR), "index.html")

# /api/boot — called once on page load, returns everything frontend needs
@app.route("/api/boot", methods=["GET"])
def boot():
    sys_state = get_system_state()
    sess      = get_session()
    prog      = get_progress()
    today     = date.today().isoformat()
    if sess.get("last_session_date") != today:
        sess["streak_today"] = 0
    due_count = sum(1 for e in prog.values() if is_due(e))
    return jsonify({
        "system":  sys_state,
        "session": sess,
        "progress_summary": {
            "total_attempts":   sum(e.get("attempts",0) for e in prog.values()),
            "topics_practiced": len(prog),
            "avg_score":        avg_score(prog),
            "due_count":        due_count,
            "streak_today":     sess.get("streak_today", 0),
        },
    })

# /api/setup — clone + index (skips if already done for same URL)
@app.route("/api/setup", methods=["POST"])
def setup():
    data      = request.json or {}
    repo_url  = data.get("repo_url", "").strip()
    force     = data.get("force_reindex", False)
    sys_state = get_system_state()

    # Use stored URL if none provided
    if not repo_url:
        repo_url = sys_state.get("repo_url", "")
    if not repo_url:
        return jsonify({"error": "repo_url required"}), 400

    url_changed = sys_state.get("repo_url") != repo_url

    repo_url_pattern = re.compile(
        r"^https://(github\.com|gitlab\.com)/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+(?:\.git)?$"
    )
    if not repo_url_pattern.match(repo_url):
        return jsonify({"error": "repo_url must be a GitHub or GitLab repository URL."}), 400

    # Clone if needed
    if not REPO_DIR.exists() or url_changed:
        if REPO_DIR.exists():
            import shutil; shutil.rmtree(REPO_DIR)
        try:
            r = subprocess.run(
                ["git", "clone", "--depth", "1", "--", repo_url, str(REPO_DIR)],
                capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            app.logger.error("git clone timed out")
            return jsonify({"error": "Repository clone timed out."}), 400
        if r.returncode != 0:
            app.logger.error("git clone failed: %s", r.stderr.strip())
            return jsonify({"error": "Unable to clone repository."}), 400
        sys_state["repo_cloned"] = True
        sys_state["repo_url"]    = repo_url
        sys_state["indexed"]     = False
    elif REPO_DIR.exists():
        subprocess.run(["git", "-C", str(REPO_DIR), "pull"], capture_output=True)

    # Index if needed
    if not sys_state.get("indexed") or force or url_changed:
        count, modules = index_repo()
        sys_state.update({"indexed": True, "indexed_count": count,
                          "modules": modules, "last_indexed": datetime.now().isoformat()})
    else:
        count, modules = sys_state["indexed_count"], sys_state["modules"]

    save_json(STATE_FILE, sys_state)
    return jsonify({"indexed": count, "modules": modules,
                    "skipped_index": sys_state.get("indexed") and not force})

# /api/modules
@app.route("/api/modules", methods=["GET"])
def get_modules():
    return jsonify({"modules": get_system_state().get("modules", [])})

# /api/due — topics due for review today
@app.route("/api/due", methods=["GET"])
def get_due():
    prog = get_progress()
    due  = [{"key": k, "module": k.split("::")[0], "title": k.split("::")[-1],
              "last_score": v["scores"][-1] if v.get("scores") else 0,
              "next_review": v.get("next_review")}
             for k, v in prog.items() if is_due(v)]
    return jsonify({"due": due})

# /api/practice — generate a task and persist it to session
@app.route("/api/practice", methods=["POST"])
def practice():
    data       = request.json or {}
    module     = data.get("module", "")
    mode       = data.get("mode", "fill_blank")
    difficulty = data.get("difficulty", "medium")

    where   = {"module": module} if module else None
    results = collection.query(
        query_texts=[f"{module} java algorithm"],
        n_results=6, where=where,
    )
    if not results["documents"][0]:
        return jsonify({"error": f"No code found for module '{module}'"}), 404

    code_chunks = "\n\n---\n\n".join(results["documents"][0])

    instructions = {
        "fill_blank":  "Remove 3–5 critical lines (loop bounds, base cases, return values) replacing each with `// ???`. Keep ALL other lines intact.",
        "reconstruct": "Show ONLY the method signature(s) and a plain-English description. Student writes the full body.",
        "explain":     "Show the full code. Ask the student to annotate every logical block — what it does and WHY.",
        "cold_write":  "Describe the problem in plain English only (no code). Student writes the full solution from scratch.",
    }

    prompt = f"""You are a strict Java tutor. The student knows algorithms well but struggles with Java syntax.
Course code examples (module: {module or 'general'}):

{code_chunks}

Generate ONE focused practice task.
MODE: {instructions[mode]}
DIFFICULTY: {difficulty}

Respond ONLY in this JSON (no markdown fences):
{{
  "task_title": "concise title max 8 words",
  "source_file": "which file this is based on",
  "instructions": "clear specific instructions",
  "starter_code": "code for editor — blanks for fill_blank, signature for reconstruct, full code for explain, empty for cold_write",
  "hint": "one hint pointing to the approach without giving it away",
  "solution": "complete correct runnable Java solution",
  "concepts": ["concept1", "concept2"]
}}"""

    msg  = ai.chat.completions.create(model="llama-3.3-70b-versatile", max_tokens=2000,
                               messages=[{"role": "user", "content": prompt}])
    raw  = msg.choices[0].message.content.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
    task = json.loads(raw)
    task["mode"]   = mode
    task["module"] = module

    # Save to session — survives page refresh
    sess = get_session()
    sess.update({"current_task": task, "last_module": module,
                 "last_mode": mode, "last_difficulty": difficulty,
                 "last_session_date": date.today().isoformat()})
    save_json(SESSION_FILE, sess)

    return jsonify(task)

# /api/evaluate — score attempt, update SRS, update streak
@app.route("/api/evaluate", methods=["POST"])
def evaluate():
    data    = request.json or {}
    client_task = data.get("task", {})
    server_task = get_session().get("current_task") or {}
    task    = server_task if server_task else client_task
    attempt = data.get("attempt", "")

    prompt = f"""You are a Java tutor evaluating a student's attempt.

TASK: {task.get('instructions')}
REFERENCE SOLUTION: {task.get('solution')}
STUDENT ATTEMPT:
{attempt}

Respond ONLY in this JSON:
{{
  "score": <0-100>,
  "verdict": "correct" | "partial" | "incorrect",
  "what_went_well": "specific praise",
  "what_to_fix": "the most important correction with the right approach shown",
  "key_insight": "the one concept to understand to master this",
  "next_difficulty": "easier" | "same" | "harder"
}}"""

    msg      = ai.chat.completions.create(model="llama-3.3-70b-versatile", max_tokens=800,
                                   messages=[{"role": "user", "content": prompt}])
    raw      = msg.choices[0].message.content.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
    feedback = json.loads(raw)

    # SRS
    prog  = get_progress()
    key   = f"{task.get('module','general')}::{task.get('task_title','unknown')}"
    prog[key] = srs_update(prog.get(key, {}), feedback["score"])
    save_json(PROGRESS_FILE, prog)

    # Streak
    sess  = get_session()
    today = date.today().isoformat()
    sess["streak_today"]     = sess.get("streak_today", 0) + 1 if sess.get("last_session_date") == today else 1
    sess["last_session_date"] = today
    sess["current_task"]     = None
    save_json(SESSION_FILE, sess)

    feedback["srs_interval"] = prog[key]["interval_days"]
    feedback["next_review"]  = prog[key]["next_review"]
    return jsonify(feedback)

# /api/progress
@app.route("/api/progress", methods=["GET"])
def get_progress_api():
    prog     = get_progress()
    by_mod   = {}
    for key, entry in prog.items():
        mod = key.split("::")[0]
        m   = by_mod.setdefault(mod, {"attempts":0,"scores":[],"due":0})
        m["attempts"] += entry.get("attempts",0)
        if entry.get("scores"): m["scores"].append(entry["scores"][-1])
        if is_due(entry): m["due"] += 1
    for m in by_mod.values():
        m["avg_score"] = round(sum(m["scores"])/len(m["scores"])) if m["scores"] else 0
        del m["scores"]
    return jsonify({"total_attempts": sum(e.get("attempts",0) for e in prog.values()),
                    "topics_practiced": len(prog), "avg_score": avg_score(prog),
                    "due_count": sum(1 for e in prog.values() if is_due(e)),
                    "by_module": by_mod, "details": prog})

# /api/session PATCH — frontend can save ui state
@app.route("/api/session", methods=["PATCH"])
def patch_session():
    sess = get_session()
    sess.update(request.json or {})
    save_json(SESSION_FILE, sess)
    return jsonify(sess)

if __name__ == "__main__":
    print("━"*48)
    print("  Java Sensei  →  http://localhost:5000")
    print("━"*48)
    app.run(debug=False, port=5000)
