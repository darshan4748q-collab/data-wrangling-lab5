"""Full-stack portfolio: Python standard library + SQLite. Run: python server.py"""
import hmac, json, os, re, secrets, sqlite3, time
from contextlib import closing
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).parent
DB = Path(os.environ.get("DB_PATH", ROOT / "portfolio.db"))
PASSWORD = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(9)
TOKENS = {}  # token -> expiry
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

DEFAULT_PROJECTS = [
    ("Churn Radar", "Predicts which customers may leave and shows the reasons behind each score.", "Machine learning", "https://github.com/search?q=customer+churn+prediction+shap&type=repositories"),
    ("Scan Sorter", "An image classifier trained on a sample medical dataset, with a simple upload screen.", "Deep learning", "https://github.com/search?q=medical+image+classifier+pytorch&type=repositories"),
    ("Transit Board", "A dashboard that shows where and when city buses run late.", "Analytics", "https://github.com/search?q=public+transit+delay+dashboard&type=repositories"),
]

DEFAULT_LINKS = [
    ("github", "GitHub", "https://github.com/darshan4748q-collab"),
    ("linkedin", "LinkedIn", "https://www.linkedin.com/"),
    ("repo", "Portfolio Source Code", "https://github.com/darshan4748q-collab/data-wrangling-lab5"),
]

def safe_http_url(url):
    url = str(url or "").strip().replace("\r", "").replace("\n", "")
    return url if url.startswith(("https://", "http://")) else ""

def query(sql, args=()):
    with closing(sqlite3.connect(DB)) as con, con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql, args)]

def init_db():
    query("CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, title TEXT, summary TEXT, tag TEXT, link TEXT, clicks INTEGER DEFAULT 0)")
    query("CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, name TEXT, email TEXT, body TEXT, sent TEXT DEFAULT CURRENT_TIMESTAMP)")
    query("CREATE TABLE IF NOT EXISTS links(id INTEGER PRIMARY KEY, slug TEXT UNIQUE, label TEXT, url TEXT, clicks INTEGER DEFAULT 0, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    # Ensure clicks column exists for older portfolio.db files
    cols = {r["name"] for r in query("PRAGMA table_info(projects)")}
    if "clicks" not in cols:
        query("ALTER TABLE projects ADD COLUMN clicks INTEGER DEFAULT 0")
    if not query("SELECT 1 FROM projects LIMIT 1"):
        for row in DEFAULT_PROJECTS:
            query("INSERT INTO projects(title,summary,tag,link,clicks) VALUES(?,?,?,?,0)", row)
    if not query("SELECT 1 FROM links LIMIT 1"):
        for row in DEFAULT_LINKS:
            query("INSERT INTO links(slug,label,url,clicks) VALUES(?,?,?,0)", row)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT / "public"), **k)  # only public/ is served

    def reply(self, data, status=200):
        out = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def body(self):
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 10_000:
            raise ValueError("Request is empty or too large.")
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            raise ValueError("Send JSON.")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise ValueError("Send a JSON object.")
        return data

    def authed(self):
        token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        return TOKENS.get(token, 0) > time.time()

    def redirect(self, url):
        target = safe_http_url(url)
        if not target:
            return self.reply({"error": "Invalid redirect URL."}, 400)
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        path = urlsplit(self.path).path
        m_proj = re.fullmatch(r"/go/projects/(\d{1,12})", path)
        if m_proj:
            pid = int(m_proj[1])
            rows = query("SELECT link FROM projects WHERE id=?", (pid,))
            if not rows or not safe_http_url(rows[0]["link"]):
                return self.reply({"error": "Project link not found."}, 404)
            query("UPDATE projects SET clicks = COALESCE(clicks, 0) + 1 WHERE id=?", (pid,))
            return self.redirect(rows[0]["link"])
        m_link = re.fullmatch(r"/go/([a-z0-9][a-z0-9_-]{0,39})", path)
        if m_link:
            slug = m_link[1]
            rows = query("SELECT url FROM links WHERE slug=?", (slug,))
            if not rows or not safe_http_url(rows[0]["url"]):
                return self.reply({"error": "Redirect link not found."}, 404)
            query("UPDATE links SET clicks = COALESCE(clicks, 0) + 1 WHERE slug=?", (slug,))
            return self.redirect(rows[0]["url"])
        if path == "/api/health":
            return self.reply({"ok": True})
        if path == "/api/projects":
            return self.reply(query("SELECT * FROM projects ORDER BY id"))
        if path == "/api/links":
            return self.reply(query("SELECT * FROM links ORDER BY id"))
        if path == "/api/messages":
            if not self.authed():
                return self.reply({"error": "Log in first."}, 401)
            return self.reply(query("SELECT * FROM messages ORDER BY id DESC"))
        super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            data = self.body()
            field = lambda k, n: str(data.get(k, "")).strip()[:n]
            if path == "/api/login":
                if not hmac.compare_digest(field("password", 200).encode(), PASSWORD.encode()):
                    time.sleep(1)
                    return self.reply({"error": "Wrong password."}, 401)
                token = secrets.token_urlsafe(32)
                TOKENS[token] = time.time() + 3600
                return self.reply({"token": token})
            if path == "/api/messages":
                name, email, msg = field("name", 80), field("email", 120), field("body", 2000)
                if not (name and msg and EMAIL.match(email)):
                    return self.reply({"error": "Enter your name, a valid email and a message."}, 400)
                query("INSERT INTO messages(name,email,body) VALUES(?,?,?)", (name, email, msg))
                return self.reply({"ok": True}, 201)
            if path == "/api/projects":
                if not self.authed():
                    return self.reply({"error": "Log in first."}, 401)
                title, summary, tag, link = field("title", 80), field("summary", 300), field("tag", 40), field("link", 300)
                if not (title and summary and tag) or (link and not safe_http_url(link)):
                    return self.reply({"error": "Fill in title, summary and tag. Links start with http."}, 400)
                query("INSERT INTO projects(title,summary,tag,link,clicks) VALUES(?,?,?,?,0)", (title, summary, tag, safe_http_url(link)))
                return self.reply({"ok": True}, 201)
            if path == "/api/links":
                if not self.authed():
                    return self.reply({"error": "Log in first."}, 401)
                slug, label, url = field("slug", 40).lower(), field("label", 80), field("url", 500)
                if not (SLUG.match(slug) and label and safe_http_url(url)):
                    return self.reply({"error": "Use a valid lowercase slug, label, and http(s) URL."}, 400)
                query(
                    "INSERT INTO links(slug,label,url,clicks,updated_at) VALUES(?,?,?,0,CURRENT_TIMESTAMP) "
                    "ON CONFLICT(slug) DO UPDATE SET label=excluded.label, url=excluded.url, updated_at=CURRENT_TIMESTAMP",
                    (slug, label, safe_http_url(url)),
                )
                return self.reply({"ok": True}, 201)
            self.reply({"error": "Not found."}, 404)
        except (ValueError, json.JSONDecodeError) as e:
            self.reply({"error": str(e)}, 400)

    def do_DELETE(self):
        path = urlsplit(self.path).path
        m = re.fullmatch(r"/api/(projects|messages|links)/(\d{1,12})", path)
        if not m:
            return self.reply({"error": "Not found."}, 404)
        if not self.authed():
            return self.reply({"error": "Log in first."}, 401)
        query(f"DELETE FROM {m[1]} WHERE id=?", (int(m[2]),))
        self.reply({"ok": True})

if __name__ == "__main__":
    init_db()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", 8000))
    print(f"Site:  http://localhost:{port}\nAdmin: http://localhost:{port}/admin.html\nAdmin password: {PASSWORD}", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
