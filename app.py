"""Nova - a small AI chatbot with web search and long-term memory."""
import os, re, json, sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
from flask import Flask, request, jsonify, render_template
from dotenv import load_dotenv
from flask_cors import CORS

load_dotenv()
API_KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
DB_PATH = os.getenv("DB_PATH", "nova.db")
APP_TZ = os.getenv("APP_TZ", "Asia/Kolkata")
DATE_Q = re.compile(r"(today.?s? date|date today|what day|current date|what.?s the date|time now|what time)", re.I)
HISTORY_LIMIT = 20          # recent messages sent to the model (short-term memory)
MAX_FACTS_PER_TURN = 3
UID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
# Facts we refuse to store (IDs, secrets, card-like numbers).
BLOCKED = re.compile(r"password|passcode|otp|\bpin\b|aadhaar|passport|card number|cvv|\d{9,}", re.I)

app = Flask(__name__)
# Allow the GitHub Pages frontend (and local testing) to call this API.
CORS(app, origins=["https://jiveshchauhan2103.github.io", "http://127.0.0.1:5000", "http://localhost:5000"])


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY, user_id TEXT, role TEXT, content TEXT, sources TEXT);
        CREATE TABLE IF NOT EXISTS facts(
            id INTEGER PRIMARY KEY, user_id TEXT, fact TEXT, UNIQUE(user_id, fact));
        """)


init_db()


def gemini(system, contents, json_mode=False):
    body = {"system_instruction": {"parts": [{"text": system}]}, "contents": contents}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        headers={"x-goog-api-key": API_KEY or ""}, json=body, timeout=60)
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def web_search(query):
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        rows = DDGS().text(query, max_results=5)
        return [{"title": r["title"], "url": r["href"], "snippet": r["body"]} for r in rows]
    except Exception:
        return []


def extract_facts(user_msg, reply):
    """Ask the model for durable facts worth remembering about the user."""
    system = ('Extract at most 3 short, lasting facts about the USER (name, course, goals, '
              'preferences) from this exchange. Ignore passwords, ID or card numbers, and '
              'temporary details. Reply ONLY with a JSON array of strings, or [].')
    text = f"User: {user_msg}\nAssistant: {reply}"
    try:
        out = json.loads(gemini(system, [{"role": "user", "parts": [{"text": text}]}], True))
        return [f.strip()[:200] for f in out if isinstance(f, str) and f.strip()
                and not BLOCKED.search(f)][:MAX_FACTS_PER_TURN]
    except Exception:
        return []


def uid_from(req):
    uid = req.headers.get("X-User-Id", "")
    return uid if UID_RE.match(uid) else None


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/history")
def history():
    uid = uid_from(request)
    if not uid:
        return jsonify([]), 400
    with db() as c:
        rows = c.execute("SELECT role, content, sources FROM messages WHERE user_id=? ORDER BY id",
                         (uid,)).fetchall()
    return jsonify([{"role": r["role"], "content": r["content"],
                     "sources": json.loads(r["sources"] or "[]")} for r in rows])


@app.post("/api/chat")
def chat():
    uid = uid_from(request)
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()[:4000]
    if not uid or not msg:
        return jsonify(error="Missing user id or message."), 400
    if not API_KEY:
        return jsonify(error="Server has no GEMINI_API_KEY set."), 500

    with db() as c:
        facts = [r["fact"] for r in c.execute("SELECT fact FROM facts WHERE user_id=?", (uid,))]
        past = c.execute("SELECT role, content FROM messages WHERE user_id=? ORDER BY id DESC LIMIT ?",
                         (uid, HISTORY_LIMIT)).fetchall()[::-1]

    now = datetime.now(ZoneInfo(APP_TZ)).strftime("%A, %d %B %Y, %I:%M %p")
    system = (f"You are Nova, a friendly, accurate AI assistant. Use Markdown. Be concise.\n"
              f"Today's date and time is {now} ({APP_TZ}). This is correct: trust it over web results "
              f"and over your own memory. Never guess facts. If you are not sure, or the web results "
              f"don't answer the question, say so plainly instead of inventing details.")
    if facts:
        system += "\n\nThings you know about this user:\n- " + "\n- ".join(facts)
    sources = []
    if data.get("search") and not DATE_Q.search(msg):
        sources = web_search(msg)
        if sources:
            system += ("\n\nWeb results (use them for current facts, mention source titles, "
                       "and say so if they don't answer the question):\n" +
                       "\n".join(f"[{i+1}] {s['title']} - {s['snippet']}" for i, s in enumerate(sources)))

    contents = [{"role": "user" if r["role"] == "user" else "model",
                 "parts": [{"text": r["content"]}]} for r in past]
    contents.append({"role": "user", "parts": [{"text": msg}]})

    try:
        reply = gemini(system, contents)
    except Exception as e:
        return jsonify(error=f"AI request failed: {e}"), 502

    new_facts = extract_facts(msg, reply)
    with db() as c:
        c.execute("INSERT INTO messages(user_id, role, content) VALUES(?,?,?)", (uid, "user", msg))
        c.execute("INSERT INTO messages(user_id, role, content, sources) VALUES(?,?,?,?)",
                  (uid, "assistant", reply, json.dumps(sources)))
        for f in new_facts:
            c.execute("INSERT OR IGNORE INTO facts(user_id, fact) VALUES(?,?)", (uid, f))
    return jsonify(reply=reply, sources=sources)


@app.delete("/api/history")
def clear_history():
    uid = uid_from(request)
    if not uid:
        return jsonify(error="bad id"), 400
    with db() as c:
        c.execute("DELETE FROM messages WHERE user_id=?", (uid,))
    return jsonify(ok=True)


@app.get("/api/memory")
def get_memory():
    uid = uid_from(request)
    if not uid:
        return jsonify([]), 400
    with db() as c:
        rows = c.execute("SELECT id, fact FROM facts WHERE user_id=? ORDER BY id", (uid,)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.delete("/api/memory")
def clear_memory():
    uid = uid_from(request)
    if not uid:
        return jsonify(error="bad id"), 400
    fid = request.args.get("id")
    with db() as c:
        if fid:
            c.execute("DELETE FROM facts WHERE user_id=? AND id=?", (uid, fid))
        else:
            c.execute("DELETE FROM facts WHERE user_id=?", (uid,))
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
