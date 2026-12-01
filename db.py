"""Database + shared logic (web admin and Telegram bot both use this)."""
import os, re, sqlite3, uuid
from contextlib import contextmanager

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DATA_DIR", os.path.join(BASE, "data"))
UPLOADS = os.path.join(DATA, "uploads")
DB = os.path.join(DATA, "site.db")
VIDEO_EXT = {".mp4", ".webm", ".m4v", ".mov"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY,
  subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
  name TEXT NOT NULL, UNIQUE(subject_id,name));
CREATE TABLE IF NOT EXISTS videos(id INTEGER PRIMARY KEY,
  lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
  title TEXT NOT NULL, description TEXT DEFAULT '', filename TEXT, youtube TEXT,
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS likes(video_id INTEGER REFERENCES videos(id) ON DELETE CASCADE,
  visitor TEXT, PRIMARY KEY(video_id,visitor));
CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY,
  video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
  name TEXT, body TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS hits(id INTEGER PRIMARY KEY, visitor TEXT,
  video_id INTEGER REFERENCES videos(id) ON DELETE CASCADE,
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS tg_admins(chat_id INTEGER PRIMARY KEY);
"""

@contextmanager
def connect():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()

def q(sql, *a):
    with connect() as c:
        return c.execute(sql, a).fetchall()

def one(sql, *a):
    r = q(sql, *a)
    return r[0] if r else None

def run(sql, *a):
    with connect() as c:
        return c.execute(sql, a).lastrowid

def init():
    os.makedirs(UPLOADS, exist_ok=True)
    fresh = not os.path.exists(DB)
    with connect() as c:
        c.executescript(SCHEMA)
        if fresh:
            c.executemany("INSERT INTO subjects(name) VALUES(?)", [("Physics",), ("Chemistry",)])

def youtube_id(url):
    m = re.search(r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:\S*&)?v=|embed/|shorts/|live/))([\w-]{11})(?![\w-])", url or "")
    return m.group(1) if m else None

def new_filename(original):
    ext = os.path.splitext(original or "")[1].lower()
    return uuid.uuid4().hex + ext if ext in VIDEO_EXT else None

def add_subject(name):
    name = name.strip()[:60]
    if not name or one("SELECT 1 FROM subjects WHERE name=?", name):
        return None
    return run("INSERT INTO subjects(name) VALUES(?)", name)

def add_lesson(subject_id, name):
    name = name.strip()[:100]
    if (not name or not one("SELECT 1 FROM subjects WHERE id=?", subject_id)
            or one("SELECT 1 FROM lessons WHERE subject_id=? AND name=?", subject_id, name)):
        return None
    return run("INSERT INTO lessons(subject_id,name) VALUES(?,?)", subject_id, name)

def add_video(lesson_id, title, description="", filename=None, youtube=None):
    return run("INSERT INTO videos(lesson_id,title,description,filename,youtube) VALUES(?,?,?,?,?)",
               lesson_id, title.strip()[:150], description.strip()[:2000], filename, youtube)

def delete(kind, ident):
    """Delete a subject / lesson / video / comment, and any video files under it."""
    where = {"subject": "l.subject_id=?", "lesson": "l.id=?", "video": "v.id=?"}.get(kind)
    files = []
    if where:
        files = [r["filename"] for r in q(
            f"SELECT v.filename FROM videos v JOIN lessons l ON l.id=v.lesson_id WHERE {where}", ident)]
    table = {"subject": "subjects", "lesson": "lessons", "video": "videos", "comment": "comments"}[kind]
    run(f"DELETE FROM {table} WHERE id=?", ident)
    for f in files:
        if f:
            try:
                os.remove(os.path.join(UPLOADS, f))
            except FileNotFoundError:
                pass

VIDEO_SQL = """SELECT v.*, l.name lesson, s.name subject, s.id subject_id,
 (SELECT COUNT(*) FROM hits h WHERE h.video_id=v.id) views,
 (SELECT COUNT(*) FROM likes k WHERE k.video_id=v.id) likes,
 (SELECT COUNT(*) FROM comments c WHERE c.video_id=v.id) ncomments
 FROM videos v JOIN lessons l ON l.id=v.lesson_id JOIN subjects s ON s.id=l.subject_id"""

def stats():
    # Times are stored in UTC; +5:30 shows Sri Lanka days.
    day = "date(created,'+5 hours','+30 minutes')"
    today = "date('now','+5 hours','+30 minutes')"
    n = lambda sql: one(sql)[0]
    return {
        "visitors": n("SELECT COUNT(DISTINCT visitor) FROM hits"),
        "today": n(f"SELECT COUNT(DISTINCT visitor) FROM hits WHERE {day}={today}"),
        "pageviews": n("SELECT COUNT(*) FROM hits"),
        "videoviews": n("SELECT COUNT(*) FROM hits WHERE video_id IS NOT NULL"),
        "videos": n("SELECT COUNT(*) FROM videos"),
        "likes": n("SELECT COUNT(*) FROM likes"),
        "comments": n("SELECT COUNT(*) FROM comments"),
        "daily": q(f"""WITH RECURSIVE d(x) AS (SELECT date({today},'-13 days') UNION ALL
                   SELECT date(x,'+1 day') FROM d WHERE x<{today})
                   SELECT x day, COUNT(DISTINCT h.visitor) n FROM d
                   LEFT JOIN hits h ON date(h.created,'+5 hours','+30 minutes')=x
                   GROUP BY x ORDER BY x"""),
        "top": q(VIDEO_SQL + " ORDER BY views DESC, likes DESC LIMIT 10"),
    }
