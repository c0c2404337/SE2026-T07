import os
import json
import time
import sqlite3
import urllib.request
from datetime import date, datetime
from functools import wraps
from pathlib import Path

from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, session, url_for)

BASE = Path(__file__).parent


def load_env():
    env = BASE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
DB_PATH = os.environ.get("APP_DB", str(BASE / "app.db"))
STAFF_CODE = os.environ.get("STAFF_CODE", "staff2026")
API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
LINE_TOKEN = os.environ.get("LINE_CHANNEL_TOKEN", "")
DIFY_URL = os.environ.get("DIFY_API_URL", "https://api.dify.ai/v1").rstrip("/")
DIFY_KEY = os.environ.get("DIFY_API_KEY", "")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, nickname TEXT UNIQUE NOT NULL, role TEXT NOT NULL,
  bio TEXT DEFAULT '', line_id TEXT DEFAULT '', terms_at TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS articles(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, topic TEXT NOT NULL, keywords TEXT NOT NULL,
  content TEXT NOT NULL, source TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS article_history(
  id INTEGER PRIMARY KEY, article_id INTEGER, updated TEXT, editor TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS questions(
  id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT, body TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS answers(
  id INTEGER PRIMARY KEY, question_id INTEGER, user_id INTEGER, body TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS ratings(
  answer_id INTEGER, user_id INTEGER, PRIMARY KEY(answer_id, user_id));
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY, user_id INTEGER, text TEXT, link TEXT,
  is_read INTEGER DEFAULT 0, created TEXT);
CREATE TABLE IF NOT EXISTS coupons(
  id INTEGER PRIMARY KEY, shop TEXT, title TEXT, detail TEXT, start_date TEXT, end_date TEXT);
CREATE TABLE IF NOT EXISTS chat_messages(
  id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, text TEXT, sources TEXT, mode TEXT, seconds REAL, created TEXT);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, kind TEXT, target_id INTEGER, user_id INTEGER, reason TEXT, created TEXT, done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS qa_log(
  id INTEGER PRIMARY KEY, user_id INTEGER, question TEXT, answer TEXT,
  article_id INTEGER, mode TEXT, seconds REAL, created TEXT);
"""

GOMI_SRC = "八王子市「八王子市のごみ・資源物の出し方について」(令和7年3月)"
SEED_ARTICLES = [
    ("rule", "ごみの指定収集袋", "ごみ袋,指定袋,収集袋,可燃ごみ,不燃ごみ,燃えるごみ,燃えないごみ,袋",
     "可燃ごみと不燃ごみは「八王子市指定収集袋」に入れて出します。可燃ごみ用は青色、不燃ごみ用は黄色です。指定収集袋でないと収集されません。袋は、近くのスーパーやコンビニなどの取扱店で買えます。",
     GOMI_SRC, "2026-12-10"),
    ("rule", "ごみの収集日", "収集日,ごみの日,何曜日,カレンダー,いつ出す,ごみ出し",
     "収集日は地域によって異なります。『家庭用ごみ・資源物収集カレンダー&出し方』で自分の地域の収集日を確認し、決められた日時に指定の場所へ出します。ごみカレンダーアプリ「さんあ~る」でも、収集日の確認と通知の受け取りができます。",
     GOMI_SRC + "、ごみカレンダーアプリ「さんあ~る」案内", "2026-12-10"),
    ("rule", "粗大ごみ", "粗大ごみ,大きいごみ,家具,5kg",
     "5kg以上のものや、市の指定収集袋に入りきらないものは粗大ごみになります。受付は、ごみ総合相談センター 0570-550-530(ナビダイヤル1番)です。",
     GOMI_SRC, "2026-12-10"),
    ("rule", "モバイルバッテリー・電池", "電池,バッテリー,モバイルバッテリー,充電式,有害ごみ",
     "モバイルバッテリーなどの小型充電式電池は、必ず「有害ごみ」で出します。収集車両の火災が起きているためです。",
     GOMI_SRC, "2026-12-10"),
    ("rule", "ごみの分別・相談窓口", "分別,分け方,分別辞典,ごみ,相談,問い合わせ,さんあ~る",
     "品目ごとの分別は、アプリ「さんあ~る」の分別辞典(50音順)で調べられます。ごみの出し方の相談は、ごみ総合相談センター 042-696-5353(8:30~17:15、土日・年末年始は休み)です。",
     GOMI_SRC + "、ごみカレンダーアプリ「さんあ~る」案内", "2026-12-10"),
    ("rule", "転入の手続き", "転入,転入届,住民票,届出,引っ越し,手続き,転出",
     "引っ越した日から14日以内に、新しい住所の市区町村で転入届を出します。先に、前の市区町村で転出の届出をします。窓口や必要書類は、八王子市の公式ホームページで確認してください。",
     "住民基本台帳法にもとづく全国共通の手続き(八王子市の窓口詳細は要確認)", "2026-12-10"),
    ("rule", "町会・自治会", "自治会,町会,町内会,入会,加入",
     "町会・自治会は、地域の住民が自主的につくる団体で、加入は任意です。八王子市町会自治会連合会は347団体で構成されています(令和2年)。加入したい場合は、地域の町会・自治会か市の担当窓口に問い合わせます。",
     "東京都生活文化局「八王子市町会自治会連合会」事例紹介", "2026-12-10"),
    ("rule", "防災・避難", "防災,避難,避難場所,避難所,ハザードマップ,洪水,土砂,地震,災害",
     "八王子市は「八王子市総合防災ガイドブック(土砂災害・洪水ハザードマップ)」を公表しています。近くの避難場所・避難所は、ガイドブックや市のホームページで確認してください。浅川や谷地川沿いの低い土地は、浸水のリスクがあります。",
     "東京都建設局資料(八王子市の取り組み)ほか", "2026-12-10"),
    ("event", "地域イベント", "イベント,お祭り,祭り,催し",
     "地域のイベントは、町会・自治会や施設が主催します。日程は、このアプリのお知らせや掲示板で確認できます。",
     "試作用のサンプル(要確認)", "2026-12-10"),
]
SEED_COUPONS = [
    ("サンプル商店(仮)", "コーヒー1杯サービス", "アプリ画面を見せてください。", "2026-12-01", "2027-03-31"),
    ("サンプル書店(仮)", "文具10%引き", "期間が終了した例です。", "2026-01-01", "2026-03-31"),
]


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    for t in ("questions", "answers"):
        cols = [r[1] for r in db.execute("PRAGMA table_info(" + t + ")")]
        if "hidden" not in cols:
            db.execute("ALTER TABLE " + t + " ADD COLUMN hidden INTEGER DEFAULT 0")
    if db.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0:
        db.executemany("INSERT INTO articles(kind,topic,keywords,content,source,updated) VALUES(?,?,?,?,?,?)", SEED_ARTICLES)
    if db.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0:
        db.executemany("INSERT INTO coupons(shop,title,detail,start_date,end_date) VALUES(?,?,?,?,?)", SEED_COUPONS)
    db.commit()
    db.close()


def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    return get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def login_required(roles=None):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **k):
            u = current_user()
            if u is None:
                flash("ログインしてください。", "warn")
                return redirect(url_for("login", next=request.path))
            if roles and u["role"] not in roles:
                abort(403)
            return f(*a, **k)
        return wrapper
    return deco


def active_coupons(db):
    today = date.today().isoformat()
    return db.execute("SELECT * FROM coupons WHERE start_date<=? AND end_date>=? ORDER BY end_date",
                      (today, today)).fetchall()


@app.context_processor
def inject():
    u = current_user()
    unread = 0
    ad = None
    if u:
        unread = get_db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (u["id"],)).fetchone()[0]
    cs = active_coupons(get_db())
    if cs:
        ad = cs[0]
    return dict(me=u, unread=unread, ad=ad, ROLE={"newcomer": "転入者", "resident": "居住者", "staff": "更新担当者"})


def notify(db, user_id, text, link):
    db.execute("INSERT INTO notifications(user_id,text,link,created) VALUES(?,?,?,?)", (user_id, text, link, now()))
    u = db.execute("SELECT line_id FROM users WHERE id=?", (user_id,)).fetchone()
    if LINE_TOKEN and u and u["line_id"]:
        try:
            body = json.dumps({"to": u["line_id"], "messages": [{"type": "text", "text": text}]}).encode()
            req = urllib.request.Request("https://api.line.me/v2/bot/message/push", data=body, headers={
                "Authorization": "Bearer " + LINE_TOKEN, "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5)
        except Exception:
            pass


def search_articles(q, db, limit=3):
    scored = []
    for a in db.execute("SELECT * FROM articles"):
        score = sum(len(k) for k in a["keywords"].split(",") if k and k in q)
        if a["topic"] in q:
            score += 5
        if score > 0:
            scored.append((score, a["id"], a))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [a for _, _, a in scored[:limit]]


def find_article(q, db):
    hits = search_articles(q, db, 1)
    return hits[0] if hits else None


def generate_answer(q, article):
    if not API_KEY:
        return article["content"], "公式情報をそのまま表示"
    system = ("あなたは八王子市の転入者向けの案内役です。次の公式情報だけを根拠に、100字程度で答えてください。"
              "公式情報に書かれていないことは、「公式情報に記載がありません」と答えてください。")
    body = json.dumps({"model": MODEL, "max_tokens": 400, "system": system, "messages": [
        {"role": "user", "content": "公式情報:" + article["content"] + "\n質問:" + q}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)
        return data["content"][0]["text"], "Claude API"
    except Exception:
        return article["content"], "公式情報をそのまま表示(API エラー)"


@app.route("/")
def index():
    q = request.args.get("q")
    result = None
    error = None
    if q is not None:
        q = q.strip()
        if not q:
            error = "質問を入力してください。"
        else:
            db = get_db()
            t0 = time.perf_counter()
            art = find_article(q, db)
            result = {"article": art}
            if art:
                text, mode = generate_answer(q, art)
                secs = round(time.perf_counter() - t0, 2)
                result.update(text=text, mode=mode, seconds=secs)
                u = current_user()
                db.execute("INSERT INTO qa_log(user_id,question,answer,article_id,mode,seconds,created) VALUES(?,?,?,?,?,?,?)",
                           (u["id"] if u else None, q, text, art["id"], mode, secs, now()))
                db.commit()
    return render_template("index.html", q=q or "", result=result, error=error)


@app.route("/info")
def info():
    kw = request.args.get("kw", "").strip()
    kind = request.args.get("kind", "")
    sql, params = "SELECT * FROM articles WHERE 1=1", []
    if kw:
        sql += " AND (topic LIKE ? OR content LIKE ? OR keywords LIKE ?)"
        params += ["%" + kw + "%"] * 3
    if kind in ("rule", "event"):
        sql += " AND kind=?"
        params.append(kind)
    rows = get_db().execute(sql + " ORDER BY updated DESC, id", params).fetchall()
    return render_template("info.html", rows=rows, kw=kw, kind=kind)


@app.route("/info/<int:aid>")
def info_detail(aid):
    db = get_db()
    a = db.execute("SELECT * FROM articles WHERE id=?", (aid,)).fetchone() or abort(404)
    hist = db.execute("SELECT * FROM article_history WHERE article_id=? ORDER BY id DESC", (aid,)).fetchall()
    return render_template("info_detail.html", a=a, hist=hist)


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        nick = request.form.get("nickname", "").strip()
        role = request.form.get("role", "")
        code = request.form.get("code", "")
        if not nick or len(nick) > 20:
            flash("ニックネームは1〜20文字で入力してください。", "err")
        elif role not in ("newcomer", "resident", "staff"):
            flash("利用者の種類を選んでください。", "err")
        elif not request.form.get("agree"):
            flash("利用規約に同意してください。", "err")
        elif role == "staff" and code != STAFF_CODE:
            flash("更新担当者コードが違います。", "err")
        else:
            db = get_db()
            u = db.execute("SELECT * FROM users WHERE nickname=?", (nick,)).fetchone()
            if u and u["role"] != role:
                flash("このニックネームは、別の種類で使われています。", "err")
            else:
                if not u:
                    cur = db.execute("INSERT INTO users(nickname,role,terms_at,created) VALUES(?,?,?,?)", (nick, role, now(), now()))
                    uid = cur.lastrowid
                    db.commit()
                else:
                    uid = u["id"]
                session.clear()
                session["uid"] = uid
                nxt = request.args.get("next", "/")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/profile", methods=["GET", "POST"])
@login_required()
def profile():
    db = get_db()
    u = current_user()
    if request.method == "POST":
        bio = request.form.get("bio", "")[:200]
        line_id = request.form.get("line_id", "").strip()[:60]
        db.execute("UPDATE users SET bio=?, line_id=? WHERE id=?", (bio, line_id, u["id"]))
        db.commit()
        flash("プロフィールを保存しました。", "ok")
        return redirect(url_for("profile"))
    stats = db.execute("""SELECT COUNT(DISTINCT a.id) AS n, COUNT(r.user_id) AS r FROM answers a
                          LEFT JOIN ratings r ON r.answer_id=a.id WHERE a.user_id=?""", (u["id"],)).fetchone()
    return render_template("profile.html", stats=stats, line_ready=bool(LINE_TOKEN))


@app.route("/board")
def board():
    rows = get_db().execute("""SELECT q.*, u.nickname, u.role,
        (SELECT COUNT(*) FROM answers a WHERE a.question_id=q.id AND a.hidden=0) AS n
        FROM questions q JOIN users u ON u.id=q.user_id WHERE q.hidden=0 ORDER BY q.id DESC""").fetchall()
    return render_template("board.html", rows=rows)


@app.route("/board/new", methods=["GET", "POST"])
@login_required()
def board_new():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        if not title or not body:
            flash("タイトルと内容を入力してください。", "err")
        elif len(title) > 60 or len(body) > 1000:
            flash("文字数が多すぎます。", "err")
        else:
            db = get_db()
            cur = db.execute("INSERT INTO questions(user_id,title,body,created) VALUES(?,?,?,?)",
                             (current_user()["id"], title, body, now()))
            db.commit()
            return redirect(url_for("question", qid=cur.lastrowid))
    return render_template("board_new.html", title=request.args.get("title", ""))


@app.route("/board/<int:qid>")
def question(qid):
    db = get_db()
    q = db.execute("SELECT q.*, u.nickname, u.role FROM questions q JOIN users u ON u.id=q.user_id WHERE q.id=? AND q.hidden=0", (qid,)).fetchone() or abort(404)
    ans = db.execute("""SELECT a.*, u.nickname, u.role,
        (SELECT COUNT(*) FROM ratings r WHERE r.answer_id=a.id) AS score
        FROM answers a JOIN users u ON u.id=a.user_id WHERE a.question_id=? AND a.hidden=0 ORDER BY a.id""", (qid,)).fetchall()
    me = current_user()
    rated = set()
    if me:
        rated = {r["answer_id"] for r in db.execute("SELECT answer_id FROM ratings WHERE user_id=?", (me["id"],))}
    return render_template("question.html", q=q, ans=ans, rated=rated)


@app.route("/board/<int:qid>/answer", methods=["POST"])
@login_required(roles=("resident", "staff"))
def answer(qid):
    db = get_db()
    q = db.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone() or abort(404)
    body = request.form.get("body", "").strip()
    if not body or len(body) > 1000:
        flash("回答を入力してください(1000文字まで)。", "err")
        return redirect(url_for("question", qid=qid))
    me = current_user()
    db.execute("INSERT INTO answers(question_id,user_id,body,created) VALUES(?,?,?,?)", (qid, me["id"], body, now()))
    if q["user_id"] != me["id"]:
        notify(db, q["user_id"], "あなたの質問「" + q["title"] + "」に回答が付きました。", url_for("question", qid=qid))
    db.commit()
    flash("回答を投稿しました。", "ok")
    return redirect(url_for("question", qid=qid))


@app.route("/answer/<int:aid>/rate", methods=["POST"])
@login_required()
def rate(aid):
    db = get_db()
    a = db.execute("SELECT * FROM answers WHERE id=?", (aid,)).fetchone() or abort(404)
    me = current_user()
    if a["user_id"] == me["id"]:
        flash("自分の回答は評価できません。", "warn")
    else:
        if db.execute("SELECT 1 FROM ratings WHERE answer_id=? AND user_id=?", (aid, me["id"])).fetchone():
            db.execute("DELETE FROM ratings WHERE answer_id=? AND user_id=?", (aid, me["id"]))
        else:
            db.execute("INSERT INTO ratings(answer_id,user_id) VALUES(?,?)", (aid, me["id"]))
        db.commit()
    return redirect(url_for("question", qid=a["question_id"]))


@app.route("/notifications")
@login_required()
def notifications():
    db = get_db()
    me = current_user()
    rows = db.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC", (me["id"],)).fetchall()
    db.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (me["id"],))
    db.commit()
    return render_template("notifications.html", rows=rows)


@app.route("/coupons")
def coupons():
    return render_template("coupons.html", rows=active_coupons(get_db()))


def post_json(url, payload, headers, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def chat_answer(q, history, conv_id, db):
    hits = search_articles(q, db)
    srcs = [{"id": a["id"], "topic": a["topic"], "source": a["source"], "updated": a["updated"]} for a in hits]
    if DIFY_KEY:
        try:
            data = post_json(DIFY_URL + "/chat-messages",
                             {"inputs": {}, "query": q, "response_mode": "blocking",
                              "conversation_id": conv_id or "", "user": session.get("chat_id", "guest")},
                             {"Authorization": "Bearer " + DIFY_KEY, "Content-Type": "application/json"})
            res = data.get("metadata", {}).get("retriever_resources", []) or []
            names = list(dict.fromkeys(r.get("document_name", "ナレッジ") for r in res))
            dsrc = [{"id": None, "topic": n, "source": "Dify ナレッジ", "updated": ""} for n in names]
            return data.get("answer", ""), dsrc or srcs, "Dify", data.get("conversation_id", conv_id)
        except Exception:
            pass
    if API_KEY and hits:
        ctx = "\n\n".join("【" + a["topic"] + "】" + a["content"] + "(出典:" + a["source"] + ")" for a in hits)
        msgs = [{"role": m["role"], "content": m["text"]} for m in history[-6:]]
        msgs.append({"role": "user", "content": "公式情報:\n" + ctx + "\n\n質問:" + q})
        try:
            data = post_json("https://api.anthropic.com/v1/messages",
                             {"model": MODEL, "max_tokens": 500, "messages": msgs,
                              "system": "あなたは八王子市の転入者向けの相談役です。与えられた公式情報だけを根拠に、やさしい日本語で200字以内で答えてください。書かれていないことは「公式情報に記載がありません」と答えてください。"},
                             {"x-api-key": API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"})
            return data["content"][0]["text"], srcs, "Claude API", conv_id
        except Exception:
            pass
    if not hits:
        return ("公式情報に記載がありません。言葉を変えて質問するか、掲示板で住民に質問してください。", [], "公式情報の検索", conv_id)
    text = hits[0]["content"]
    if len(hits) > 1:
        text += "\n\n関連する情報:" + "、".join(a["topic"] for a in hits[1:])
    return text, srcs, "公式情報の検索", conv_id


def chat_id():
    if "chat_id" not in session:
        session["chat_id"] = os.urandom(8).hex()
    return session["chat_id"]


@app.route("/chat", methods=["GET", "POST"])
def chat():
    db = get_db()
    cid = chat_id()
    if request.method == "POST":
        q = request.form.get("q", "").strip()[:500]
        if not q:
            flash("質問を入力してください。", "err")
            return redirect(url_for("chat"))
        rows = db.execute("SELECT role, text FROM chat_messages WHERE chat_id=? ORDER BY id", (cid,)).fetchall()
        t0 = time.perf_counter()
        text, srcs, mode, conv = chat_answer(q, rows, session.get("dify_conv"), db)
        secs = round(time.perf_counter() - t0, 2)
        if conv:
            session["dify_conv"] = conv
        db.execute("INSERT INTO chat_messages(chat_id,role,text,sources,mode,seconds,created) VALUES(?,?,?,?,?,?,?)",
                   (cid, "user", q, "[]", "", 0, now()))
        db.execute("INSERT INTO chat_messages(chat_id,role,text,sources,mode,seconds,created) VALUES(?,?,?,?,?,?,?)",
                   (cid, "assistant", text, json.dumps(srcs, ensure_ascii=False), mode, secs, now()))
        u = current_user()
        db.execute("INSERT INTO qa_log(user_id,question,answer,article_id,mode,seconds,created) VALUES(?,?,?,?,?,?,?)",
                   (u["id"] if u else None, q, text, srcs[0]["id"] if srcs else None, mode, secs, now()))
        db.commit()
        return redirect(url_for("chat") + "#end")
    msgs = []
    for r in db.execute("SELECT * FROM chat_messages WHERE chat_id=? ORDER BY id", (cid,)):
        m = dict(r)
        m["sources"] = json.loads(m["sources"] or "[]")
        msgs.append(m)
    mode = "Dify" if DIFY_KEY else ("Claude API" if API_KEY else "公式情報の検索")
    return render_template("chat.html", msgs=msgs, engine=mode)


@app.route("/chat/reset", methods=["POST"])
def chat_reset():
    db = get_db()
    db.execute("DELETE FROM chat_messages WHERE chat_id=?", (chat_id(),))
    db.commit()
    session.pop("dify_conv", None)
    return redirect(url_for("chat"))


@app.route("/report/<kind>/<int:tid>", methods=["POST"])
@login_required()
def report(kind, tid):
    if kind not in ("question", "answer"):
        abort(404)
    db = get_db()
    table = "questions" if kind == "question" else "answers"
    row = db.execute("SELECT * FROM " + table + " WHERE id=?", (tid,)).fetchone() or abort(404)
    reason = request.form.get("reason", "").strip()[:200] or "理由なし"
    me = current_user()
    if not db.execute("SELECT 1 FROM reports WHERE kind=? AND target_id=? AND user_id=? AND done=0", (kind, tid, me["id"])).fetchone():
        db.execute("INSERT INTO reports(kind,target_id,user_id,reason,created) VALUES(?,?,?,?,?)", (kind, tid, me["id"], reason, now()))
        db.commit()
    flash("通報しました。更新担当者が確認します。", "ok")
    qid = tid if kind == "question" else row["question_id"]
    return redirect(url_for("question", qid=qid))


@app.route("/admin/report/<int:rid>", methods=["POST"])
@login_required(roles=("staff",))
def admin_report(rid):
    db = get_db()
    r = db.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone() or abort(404)
    action = request.form.get("action")
    table = "questions" if r["kind"] == "question" else "answers"
    if action == "hide":
        db.execute("UPDATE " + table + " SET hidden=1 WHERE id=?", (r["target_id"],))
        flash("投稿を非表示にしました。", "ok")
    else:
        flash("通報を問題なしとして処理しました。", "ok")
    db.execute("UPDATE reports SET done=1 WHERE kind=? AND target_id=?", (r["kind"], r["target_id"]))
    db.commit()
    return redirect(url_for("admin"))


@app.route("/admin")
@login_required(roles=("staff",))
def admin():
    db = get_db()
    return render_template("admin.html",
                           arts=db.execute("SELECT * FROM articles ORDER BY id").fetchall(),
                           cps=db.execute("SELECT * FROM coupons ORDER BY end_date DESC").fetchall(),
                           logs=db.execute("SELECT * FROM qa_log ORDER BY id DESC LIMIT 20").fetchall(),
                           reports=db.execute("""SELECT r.*, COALESCE(q.title, a.body) AS text FROM reports r
                               LEFT JOIN questions q ON r.kind='question' AND q.id=r.target_id
                               LEFT JOIN answers a ON r.kind='answer' AND a.id=r.target_id
                               WHERE r.done=0 ORDER BY r.id""").fetchall(),
                           today=date.today().isoformat())


def valid_date(s):
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


@app.route("/admin/article", methods=["GET", "POST"])
@app.route("/admin/article/<int:aid>", methods=["GET", "POST"])
@login_required(roles=("staff",))
def admin_article(aid=None):
    db = get_db()
    a = db.execute("SELECT * FROM articles WHERE id=?", (aid,)).fetchone() if aid else None
    if aid and not a:
        abort(404)
    if request.method == "POST":
        f = {k: request.form.get(k, "").strip() for k in ("kind", "topic", "keywords", "content", "source", "updated", "note")}
        if f["kind"] not in ("rule", "event") or not all([f["topic"], f["keywords"], f["content"], f["source"]]):
            flash("すべての項目を入力してください。", "err")
        elif not valid_date(f["updated"]):
            flash("更新日は 2026-12-10 の形式で入力してください。", "err")
        else:
            me = current_user()
            if a:
                db.execute("UPDATE articles SET kind=?,topic=?,keywords=?,content=?,source=?,updated=? WHERE id=?",
                           (f["kind"], f["topic"], f["keywords"], f["content"], f["source"], f["updated"], aid))
            else:
                cur = db.execute("INSERT INTO articles(kind,topic,keywords,content,source,updated) VALUES(?,?,?,?,?,?)",
                                 (f["kind"], f["topic"], f["keywords"], f["content"], f["source"], f["updated"]))
                aid = cur.lastrowid
            db.execute("INSERT INTO article_history(article_id,updated,editor,note) VALUES(?,?,?,?)",
                       (aid, f["updated"], me["nickname"], f["note"] or ("更新" if a else "新規登録")))
            if a:
                users = db.execute("SELECT DISTINCT user_id FROM qa_log WHERE article_id=? AND user_id IS NOT NULL AND user_id<>?",
                                   (aid, me["id"])).fetchall()
                for r in users:
                    notify(db, r["user_id"], "以前に見た公式情報「" + f["topic"] + "」が更新されました。", url_for("info_detail", aid=aid))
            db.commit()
            flash("公式情報を保存しました。", "ok")
            return redirect(url_for("admin"))
    return render_template("admin_article.html", a=a, today=date.today().isoformat())


@app.route("/admin/coupon", methods=["POST"])
@login_required(roles=("staff",))
def admin_coupon():
    f = {k: request.form.get(k, "").strip() for k in ("shop", "title", "detail", "start_date", "end_date")}
    if not f["shop"] or not f["title"]:
        flash("店名とクーポン名を入力してください。", "err")
    elif not (valid_date(f["start_date"]) and valid_date(f["end_date"])) or f["start_date"] > f["end_date"]:
        flash("掲載期間を、2026-12-10 の形式で、開始日 ≦ 終了日 になるように入力してください。", "err")
    else:
        db = get_db()
        db.execute("INSERT INTO coupons(shop,title,detail,start_date,end_date) VALUES(?,?,?,?,?)",
                   (f["shop"], f["title"], f["detail"], f["start_date"], f["end_date"]))
        db.commit()
        flash("クーポンを登録しました。", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/coupon/<int:cid>/delete", methods=["POST"])
@login_required(roles=("staff",))
def admin_coupon_delete(cid):
    db = get_db()
    db.execute("DELETE FROM coupons WHERE id=?", (cid,))
    db.commit()
    return redirect(url_for("admin"))


init_db()

if __name__ == "__main__":
    app.run(debug=True)
