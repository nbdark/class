import hmac, os, secrets, threading, time, uuid
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
import db, bot

try:  # optional .env file
    with open(os.path.join(db.BASE, ".env"), encoding="utf-8-sig") as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())
except FileNotFoundError:
    pass

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "nurath123"
db.init()

def secret_key():
    path = os.path.join(db.DATA, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read()

app = Flask(__name__)
app.config.update(SECRET_KEY=secret_key(), MAX_CONTENT_LENGTH=2 * 1024**3,
                  SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)

# ---------- visitors, CSRF ----------
@app.before_request
def before():
    g.visitor = request.cookies.get("vid") or uuid.uuid4().hex
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF") or ""
        if not hmac.compare_digest(sent.encode(), session["csrf"].encode()):
            abort(400, "Page eka refresh karala ayeth try karanna.")
    if request.path.startswith("/admin") and request.endpoint != "login" and not session.get("admin"):
        return redirect(url_for("login"))

@app.after_request
def after(resp):
    if not request.cookies.get("vid"):
        resp.set_cookie("vid", g.visitor, max_age=31536000, httponly=True, samesite="Lax")
    return resp

def hit(video_id=None):
    if session.get("admin"):
        return  # do not count the admin's own visits
    # the same person reloading within 30 minutes is not counted again
    if not db.one("SELECT 1 FROM hits WHERE visitor=? AND video_id IS ? AND created>datetime('now','-30 minutes')",
                  g.visitor, video_id):
        db.run("INSERT INTO hits(visitor,video_id) VALUES(?,?)", g.visitor, video_id)

# ---------- public pages ----------
@app.get("/")
def home():
    hit()
    term = request.args.get("q", "").strip()
    subjects = db.q("""SELECT s.*, COUNT(v.id) n FROM subjects s
        LEFT JOIN lessons l ON l.subject_id=s.id LEFT JOIN videos v ON v.lesson_id=l.id
        GROUP BY s.id ORDER BY s.id""")
    if term:
        like = f"%{term}%"
        videos = db.q(db.VIDEO_SQL + " WHERE v.title LIKE ? OR l.name LIKE ? OR s.name LIKE ? ORDER BY v.id DESC",
                      like, like, like)
    else:
        videos = db.q(db.VIDEO_SQL + " ORDER BY v.id DESC LIMIT 12")
    return render_template("home.html", subjects=subjects, videos=videos, term=term)

@app.get("/subject/<int:sid>")
def subject(sid):
    s = db.one("SELECT * FROM subjects WHERE id=?", sid) or abort(404)
    hit()
    lessons = [(l, db.q(db.VIDEO_SQL + " WHERE v.lesson_id=? ORDER BY v.id", l["id"]))
               for l in db.q("SELECT * FROM lessons WHERE subject_id=? ORDER BY id", sid)]
    return render_template("subject.html", s=s, lessons=lessons)

def get_video(vid):
    return db.one(db.VIDEO_SQL + " WHERE v.id=?", vid) or abort(404)

@app.get("/video/<int:vid>")
def video(vid):
    get_video(vid)
    hit(vid)
    v = get_video(vid)
    return render_template(
        "video.html", v=v,
        liked=bool(db.one("SELECT 1 FROM likes WHERE video_id=? AND visitor=?", vid, g.visitor)),
        comments=db.q("SELECT * FROM comments WHERE video_id=? ORDER BY id DESC", vid),
        more=db.q(db.VIDEO_SQL + " WHERE v.lesson_id=? AND v.id<>? ORDER BY v.id", v["lesson_id"], vid))

@app.post("/video/<int:vid>/like")
def like(vid):
    get_video(vid)
    if db.one("SELECT 1 FROM likes WHERE video_id=? AND visitor=?", vid, g.visitor):
        db.run("DELETE FROM likes WHERE video_id=? AND visitor=?", vid, g.visitor)
        liked = False
    else:
        db.run("INSERT OR IGNORE INTO likes VALUES(?,?)", vid, g.visitor)
        liked = True
    return jsonify(liked=liked, count=get_video(vid)["likes"])

last_comment = {}

@app.post("/video/<int:vid>/comment")
def comment(vid):
    get_video(vid)
    name = request.form.get("name", "").strip()[:40]
    body = request.form.get("body", "").strip()[:500]
    if time.time() - last_comment.get(request.remote_addr, 0) < 5:
        flash("Tikak inna, passe ayeth comment karanna.")
    elif name and body:
        last_comment[request.remote_addr] = time.time()
        db.run("INSERT INTO comments(video_id,name,body) VALUES(?,?,?)", vid, name, body)
    return redirect(url_for("video", vid=vid) + "#comments")

@app.get("/media/<name>")
def media(name):
    return send_from_directory(db.UPLOADS, name, conditional=True)  # supports seeking

# ---------- admin ----------
fails = {}

@app.route("/admin/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.remote_addr
        recent = [t for t in fails.get(ip, []) if time.time() - t < 600]
        if len(recent) >= 5:
            flash("Waradi password godak. Minithu 10kin try karanna.")
        elif hmac.compare_digest(request.form.get("password", "").encode(), ADMIN_PASSWORD.encode()):
            session["admin"] = True
            fails.pop(ip, None)
            return redirect(url_for("admin"))
        else:
            fails[ip] = recent + [time.time()]
            flash("Password eka waradiyi.")
    return render_template("login.html")

@app.post("/admin/logout")
def logout():
    session.pop("admin", None)
    return redirect(url_for("home"))

@app.get("/admin")
def admin():
    return render_template(
        "admin.html", stats=db.stats(),
        subjects=db.q("SELECT * FROM subjects ORDER BY id"),
        lessons=db.q("""SELECT l.*, s.name subject FROM lessons l JOIN subjects s ON s.id=l.subject_id
                        ORDER BY s.id, l.id"""),
        videos=db.q(db.VIDEO_SQL + " ORDER BY v.id DESC"),
        comments=db.q("""SELECT c.*, v.title FROM comments c JOIN videos v ON v.id=c.video_id
                         ORDER BY c.id DESC LIMIT 100"""))

@app.post("/admin/subject")
def new_subject():
    ok = db.add_subject(request.form.get("name", ""))
    flash("Subject eka add una." if ok else "Namak denna (kalin thiyena ekak behe).")
    return redirect(url_for("admin"))

@app.post("/admin/lesson")
def new_lesson():
    ok = db.add_lesson(request.form.get("subject_id", type=int), request.form.get("name", ""))
    flash("Padama add una." if ok else "Padama add karanna beri una.")
    return redirect(url_for("admin"))

@app.post("/admin/video")
def new_video():
    f = request.form
    lesson = db.one("SELECT id FROM lessons WHERE id=?", f.get("lesson_id", type=int))
    title, link, upload = f.get("title", "").strip(), f.get("youtube", "").strip(), request.files.get("file")
    filename, yt, error = None, None, None
    if not lesson or not title:
        error = "Padama saha title eka denna."
    elif upload and upload.filename:
        filename = db.new_filename(upload.filename)
        if filename:
            upload.save(os.path.join(db.UPLOADS, filename))
        else:
            error = "mp4, webm, m4v, mov file witharai."
    elif link:
        yt = db.youtube_id(link)
        error = None if yt else "YouTube link eka waradiyi."
    else:
        error = "Video file ekak hari YouTube link ekak hari denna."
    if not error:
        db.add_video(lesson["id"], title, f.get("description", ""), filename, yt)
    flash(error or "Video eka add una.")
    if request.headers.get("X-Upload"):
        return "", 204  # the page reloads itself and shows the message
    return redirect(url_for("admin"))

@app.route("/admin/video/<int:vid>", methods=["GET", "POST"])
def edit_video(vid):
    v = get_video(vid)
    if request.method == "POST":
        title = request.form.get("title", "").strip()[:150]
        lesson = db.one("SELECT id FROM lessons WHERE id=?", request.form.get("lesson_id", type=int))
        if title and lesson:
            db.run("UPDATE videos SET title=?, description=?, lesson_id=? WHERE id=?",
                   title, request.form.get("description", "").strip()[:2000], lesson["id"], vid)
            flash("Save una.")
            return redirect(url_for("admin"))
        flash("Title saha padama ona.")
    return render_template("edit.html", v=v, lessons=db.q(
        "SELECT l.*, s.name subject FROM lessons l JOIN subjects s ON s.id=l.subject_id ORDER BY s.id,l.id"))

@app.post("/admin/delete/<any(subject,lesson,video,comment):kind>/<int:ident>")
def remove(kind, ident):
    db.delete(kind, ident)
    flash("Delete una.")
    return redirect(url_for("admin"))

if __name__ == "__main__":
    token = os.environ.get("BOT_TOKEN")
    if token:
        threading.Thread(target=bot.Bot(token, ADMIN_PASSWORD).run, daemon=True).start()
    else:
        print("BOT_TOKEN nati nisa Telegram bot eka off.")
    port = int(os.environ.get("PORT", 5000))
    print(f"Site: http://localhost:{port}   Admin: http://localhost:{port}/admin")
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=port, max_request_body_size=2 * 1024**3)
    except ImportError:
        app.run(host="0.0.0.0", port=port, threaded=True)
