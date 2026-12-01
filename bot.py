"""Telegram admin bot (standard library only, long polling)."""
import hmac, json, os, shutil, time, urllib.request
import db

HELP = """Commands:
/addsubject Biology  - aluth subject ekak
/addlesson  - aluth padamak
/addvideo  - video ekak (file hari YouTube link hari) - kelinma evath hari
/list  - subject, padam, video list eka
/delete  - delete kirima
/comments  - aluth comments
/stats  - site reach
/cancel  - nawaththanna
/logout"""

class Bot:
    def __init__(self, token, password):
        # TELEGRAM_API can point to a self-hosted Bot API server (needed for files over 20MB)
        self.api = os.environ.get("TELEGRAM_API", "https://api.telegram.org").rstrip("/")
        self.token, self.password = token, password
        self.state, self.fails = {}, {}

    def call(self, method, **params):
        req = urllib.request.Request(f"{self.api}/bot{self.token}/{method}",
                                     json.dumps(params).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=70) as r:
            return json.load(r)["result"]

    def send(self, chat, text, buttons=None):
        p = {"chat_id": chat, "text": text[:4000]}
        if buttons:
            p["reply_markup"] = {"inline_keyboard": [[{"text": t[:60], "callback_data": d}] for t, d in buttons[:90]]}
        self.call("sendMessage", **p)

    def download(self, file_id, filename):
        path = self.call("getFile", file_id=file_id)["file_path"]
        target = os.path.join(db.UPLOADS, filename)
        if os.path.isabs(path) and os.path.exists(path):  # local Bot API server
            shutil.copy(path, target)
            return
        try:
            with urllib.request.urlopen(f"{self.api}/file/bot{self.token}/{path}", timeout=300) as r, \
                 open(target, "wb") as f:
                shutil.copyfileobj(r, f)
        except Exception:
            if os.path.exists(target):
                os.remove(target)
            raise

    def run(self):
        print("Telegram bot eka on.")
        offset = 0
        while True:
            try:
                for u in self.call("getUpdates", offset=offset, timeout=50):
                    offset = u["update_id"] + 1
                    try:
                        self.handle(u)
                    except Exception as e:
                        # never print the request URL, it contains the bot token
                        print("Bot error:", type(e).__name__)
                        chat = (u.get("message") or u.get("callback_query", {}).get("message", {})).get("chat", {}).get("id")
                        if chat:
                            self.send(chat, "Error ekak una. Ayeth try karanna.")
            except Exception as e:
                print("Bot connection error:", type(e).__name__)
                time.sleep(5)

    def handle(self, update):
        cb = update.get("callback_query")
        msg = cb["message"] if cb else update.get("message")
        if not msg or msg["chat"]["type"] != "private":
            return
        chat = msg["chat"]["id"]
        if cb:
            self.call("answerCallbackQuery", callback_query_id=cb["id"])
        text = "" if cb else (msg.get("text") or "").strip()
        cmd, _, arg = text.partition(" ")

        if cmd == "/login":
            return self.login(chat, arg, msg["message_id"])
        if not db.one("SELECT 1 FROM tg_admins WHERE chat_id=?", chat):
            return self.send(chat, "Admin witharai. /login password")
        if cb:
            return self.button(chat, cb["data"])

        media = msg.get("video") or msg.get("document")
        if media:
            return self.got_file(chat, media, msg.get("caption", ""))
        if cmd in ("/start", "/help"):
            return self.send(chat, HELP)
        if cmd == "/cancel":
            self.state.pop(chat, None)
            return self.send(chat, "Cancel una.")
        if cmd == "/logout":
            db.run("DELETE FROM tg_admins WHERE chat_id=?", chat)
            self.state.pop(chat, None)
            return self.send(chat, "Logout una.")
        if cmd == "/addsubject":
            if arg.strip():
                return self.send(chat, "Subject eka add una." if db.add_subject(arg) else "E nama kalin thiyenawa.")
            self.state[chat] = {"step": "subject"}
            return self.send(chat, "Subject eke nama?")
        if cmd == "/addlesson":
            return self.pick_subject(chat, "ls", "Mona subject ekatada?")
        if cmd == "/addvideo":
            self.state[chat] = {"step": "source"}
            return self.send(chat, "Video file eka hari YouTube link eka hari evanna.")
        if cmd == "/list":
            return self.listing(chat)
        if cmd == "/delete":
            return self.send(chat, "Monawada delete karanne?",
                             [("Video", "dl:video"), ("Padam", "dl:lesson"), ("Subject", "dl:subject")])
        if cmd == "/comments":
            rows = db.q("""SELECT c.*, v.title FROM comments c JOIN videos v ON v.id=c.video_id
                           ORDER BY c.id DESC LIMIT 10""")
            if not rows:
                return self.send(chat, "Comments naha.")
            for r in reversed(rows):
                self.send(chat, f"{r['title']}\n{r['name']}: {r['body']}", [("Delete", f"del:comment:{r['id']}")])
            return
        if cmd == "/stats":
            s = db.stats()
            top = "\n".join(f"{v['title']} - {v['views']} views, {v['likes']} likes" for v in s["top"][:5])
            return self.send(chat, f"Visitors: {s['visitors']} (ada {s['today']})\nPage views: {s['pageviews']}\n"
                                   f"Video views: {s['videoviews']}\nVideos: {s['videos']}\nLikes: {s['likes']}\n"
                                   f"Comments: {s['comments']}\n\nTop videos:\n{top or '-'}")
        self.text(chat, text)

    def login(self, chat, password, message_id):
        try:  # remove the password from the chat history
            self.call("deleteMessage", chat_id=chat, message_id=message_id)
        except Exception:
            pass
        recent = [t for t in self.fails.get(chat, []) if time.time() - t < 600]
        if len(recent) >= 5:
            return self.send(chat, "Waradi password godak. Minithu 10kin try karanna.")
        if hmac.compare_digest(password.strip().encode(), self.password.encode()):
            db.run("INSERT OR IGNORE INTO tg_admins VALUES(?)", chat)
            return self.send(chat, "Login una.\n\n" + HELP)
        self.fails[chat] = recent + [time.time()]
        self.send(chat, "Password eka waradiyi.")

    def pick_subject(self, chat, prefix, question):
        rows = db.q("SELECT * FROM subjects ORDER BY id")
        if not rows:
            return self.send(chat, "Kalin /addsubject karanna.")
        self.send(chat, question, [(r["name"], f"{prefix}:{r['id']}") for r in rows])

    def got_file(self, chat, media, caption):
        mime = media.get("mime_type", "video/mp4")
        name = media.get("file_name") or ("video.webm" if "webm" in mime else "video.mp4")
        if not mime.startswith("video/") or not db.new_filename(name):
            return self.send(chat, "mp4, webm, m4v, mov video witharai.")
        if self.api == "https://api.telegram.org" and media.get("file_size", 0) > 20 * 1024 * 1024:
            return self.send(chat, "Telegram bot walata 20MB ta wada loku file ganna beha. "
                                   "Web admin panel eken upload karanna, nathnam YouTube link eka evanna.")
        self.state[chat] = {"step": "choose", "file_id": media["file_id"], "name": name,
                            "title": caption.strip()}
        self.pick_subject(chat, "vs", "Mona subject ekatada?")

    def text(self, chat, text):
        st = self.state.get(chat)
        yt = db.youtube_id(text)
        if yt and (not st or st["step"] == "source"):
            self.state[chat] = {"step": "choose", "youtube": yt, "title": ""}
            return self.pick_subject(chat, "vs", "Mona subject ekatada?")
        if not st or not text or text.startswith("/"):
            return self.send(chat, HELP)
        if st["step"] == "subject":
            del self.state[chat]
            return self.send(chat, "Subject eka add una." if db.add_subject(text) else "E nama kalin thiyenawa.")
        if st["step"] == "lesson":
            del self.state[chat]
            return self.send(chat, "Padama add una." if db.add_lesson(st["subject_id"], text) else "Add karanna beri una.")
        if st["step"] == "newlesson":  # new lesson while adding a video
            lid = db.add_lesson(st["subject_id"], text)
            if not lid:
                return self.send(chat, "E padama kalin thiyenawa. Wena namak denna, nathnam /cancel.")
            return self.chosen_lesson(chat, st, lid)
        if st["step"] == "title":
            st["title"] = text
            return self.save(chat, st)
        self.send(chat, "Button ekak select karanna, nathnam /cancel.")

    def button(self, chat, data):
        parts = data.split(":")
        kind = parts[0]
        st = self.state.get(chat)
        if kind == "ls":
            self.state[chat] = {"step": "lesson", "subject_id": int(parts[1])}
            return self.send(chat, "Padame nama?")
        if kind == "vs" and st and st["step"] == "choose":
            sid = int(parts[1])
            st["subject_id"] = sid
            rows = db.q("SELECT * FROM lessons WHERE subject_id=? ORDER BY id", sid)
            return self.send(chat, "Mona padamatada?",
                             [(r["name"], f"vl:{r['id']}") for r in rows] + [("+ Aluth padamak", "vn")])
        if kind == "vn" and st and "subject_id" in st:
            st["step"] = "newlesson"
            return self.send(chat, "Aluth padame nama?")
        if kind == "vl" and st and st["step"] == "choose":
            return self.chosen_lesson(chat, st, int(parts[1]))
        if kind == "dl":
            sql = {"video": "SELECT id, title name FROM videos ORDER BY id DESC",
                   "lesson": """SELECT l.id, s.name||' / '||l.name name FROM lessons l
                                JOIN subjects s ON s.id=l.subject_id ORDER BY s.id,l.id""",
                   "subject": "SELECT id, name FROM subjects ORDER BY id"}[parts[1]]
            rows = db.q(sql)
            return self.send(chat, "Mokakda?" if rows else "Kisiwak naha.",
                             [(r["name"], f"ask:{parts[1]}:{r['id']}") for r in rows])
        if kind == "ask":
            return self.send(chat, "Sure da? Athule thiyena video okkoma delete wenawa.",
                             [("Ow, delete karanna", f"del:{parts[1]}:{parts[2]}"), ("Epa", "no")])
        if kind == "del":
            db.delete(parts[1], int(parts[2]))
            return self.send(chat, "Delete una.")
        if kind == "no":
            return self.send(chat, "Hari.")
        self.send(chat, "E button eka parana wedi. Ayeth patan ganna.")

    def chosen_lesson(self, chat, st, lesson_id):
        if not db.one("SELECT 1 FROM lessons WHERE id=?", lesson_id):
            return self.send(chat, "E padama dan naha.")
        st["lesson_id"] = lesson_id
        if st["title"]:
            return self.save(chat, st)
        st["step"] = "title"
        self.send(chat, "Video eke title eka?")

    def save(self, chat, st):
        self.state.pop(chat, None)
        if not db.one("SELECT 1 FROM lessons WHERE id=?", st["lesson_id"]):
            return self.send(chat, "E padama dan naha.")
        filename = None
        if "file_id" in st:
            self.send(chat, "Upload wenawa...")
            filename = db.new_filename(st["name"])
            self.download(st["file_id"], filename)
        db.add_video(st["lesson_id"], st["title"], filename=filename, youtube=st.get("youtube"))
        self.send(chat, "Video eka site ekata add una.")

    def listing(self, chat):
        out = []
        for s in db.q("SELECT * FROM subjects ORDER BY id"):
            out.append(f"\n{s['name']}")
            for l in db.q("SELECT * FROM lessons WHERE subject_id=? ORDER BY id", s["id"]):
                out.append(f"  - {l['name']}")
                out += [f"      * {v['title']}" for v in db.q("SELECT title FROM videos WHERE lesson_id=?", l["id"])]
        self.send(chat, "\n".join(out).strip() or "Kisiwak naha.")
