"""Shop app: pages and actions. Start it with run.py.

Designed and built by Elvin Varghese (elvinvarghese15@gmail.com), 2026.
"""
import os, io, re, hmac, secrets, sqlite3, tempfile, time, traceback, datetime as dt
from urllib.parse import urlparse
from functools import wraps
from flask import Flask, g, request, session, redirect, url_for, render_template, jsonify, flash, send_file, abort
from werkzeug.security import generate_password_hash, check_password_hash
import core, reports, licence
from core import fnum, inum

app = Flask(__name__, template_folder=os.path.join(core.RES, "templates"), static_folder=os.path.join(core.RES, "static"))
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = dt.timedelta(hours=12)


def load_secret():
    os.makedirs(core.DATA, exist_ok=True)
    f = os.path.join(core.DATA, "secret.key")
    if not os.path.exists(f):
        with open(f, "w") as fh:
            fh.write(secrets.token_hex(32))
    return open(f).read().strip()


app.secret_key = load_secret()
core.init_db()

NOW = lambda: dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
TODAY = lambda: dt.date.today()


# ------------------------------------------------------------------ plumbing
def db():
    if "db" not in g:
        g.db = core.connect()
    return g.db


@app.teardown_appcontext
def close_db(exc):
    c = g.pop("db", None)
    if c is not None:
        if exc is not None:
            c.rollback()        # a failed request never leaves half-saved data behind
        c.close()


def idle_minutes(u):
    """Minutes a login may sit unused before the screen goes back to the profile screen (0 = never)."""
    st = settings()
    return fnum(st.get("owner_idle_min"), 20) if u["role"] == "owner" else fnum(st.get("idle_min"), 5)


_last_backup_day = [None]
_failed_logins = {}
_failed_ips = {}


def daily_backup():
    d = TODAY()
    if _last_backup_day[0] != d:
        _last_backup_day[0] = d
        core.backup_today()
        try:    # remember the latest date the app has run on, so winding the clock back does not extend a licence
            c = core.connect()
            seen = c.execute("SELECT value FROM settings WHERE key='last_seen'").fetchone()
            if licence.enabled():       # remember that this copy is licensed, so removing the licence file does not unlock it
                c.execute("INSERT INTO settings(key,value) VALUES('lic_seen','1') ON CONFLICT(key) DO UPDATE SET value='1'")
                c.commit()
            if not seen or (seen[0] or "") < d.isoformat():
                c.execute("INSERT INTO settings(key,value) VALUES('last_seen',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (d.isoformat(),))
                c.commit()
            inst = c.execute("SELECT value FROM settings WHERE key='installed_on'").fetchone()
            licence.record_touch(d, inst[0] if inst else "", seen[0] if seen else "")
            c.close()
        except sqlite3.Error:
            pass


def update_state():
    """When the system was last updated, and whether the owner should ask the developer for the 6-month update."""
    from urllib.parse import quote
    st, t = settings(), TODAY()
    last = parse_date(st.get("update_last")) or parse_date(st.get("installed_on")) or t
    asked = parse_date(st.get("update_asked"))
    age = (t - last).days
    due = age >= core.UPDATE_EVERY_DAYS and not (asked and asked >= last and (t - asked).days < core.UPDATE_SNOOZE_DAYS)
    subject = f"Update request: {st['shop_name']} shop system"
    text = (f"Hello {core.APP_AUTHOR.split()[0]},\n\nOur shop system is due for its 6-month update.\n\nShop: {st['shop_name']}\nVersion: {core.APP_VERSION}\n"
            f"Last updated: {last.strftime('%d %b %Y')}\n\nThings we would like improved or added:\n- \n- \n\nThank you")
    return dict(last=last, asked=asked, age=age, months=age // 30, due=due, next=last + dt.timedelta(days=core.UPDATE_EVERY_DAYS),
                mailto=f"mailto:{core.APP_CONTACT}?subject={quote(subject)}&body={quote(text)}", text=text)


def lic():
    if "lic" not in g:
        g.lic = licence.state(settings(), TODAY())
    return g.lic


READONLY_OK = {"problem", "problem_sent", "login", "licence_activate", "report", "account", "share_download", "send_reports", "quote"}


def q(sql, a=()):
    return db().execute(sql, a).fetchall()


def q1(sql, a=()):
    return db().execute(sql, a).fetchone()


def settings():
    if "st" not in g:
        g.st = core.get_settings(db())
    return g.st


def current_user():
    if "user" not in g:
        uid = session.get("uid")
        g.user = q1("SELECT * FROM users WHERE id=? AND active=1", (uid,)) if uid else None
    return g.user


def is_owner():
    u = current_user()
    return bool(u and u["role"] == "owner")


# What a manager (a trusted senior assistant) may do on top of an assistant. The owner may do everything.
# Managers never see profit, expenses, reports, the activity log or settings.
MANAGER_CAN = {"approve",   # approve refunds and extra discounts (never a below-cost sale)
               "stock",     # count stock, do a stock-take, change parts, send goods back to a supplier
               "void",      # cancel a sale, change how it was paid
               "expenses"}  # record a shop expense (they see only the ones they typed in, never the totals)


def can(perm):
    u = current_user()
    return bool(u and (u["role"] == "owner" or (u["role"] == "manager" and perm in MANAGER_CAN)))


def needs(perm):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if not can(perm):
                if request.path.startswith("/api/"):
                    return jsonify(error="A manager or the owner must do this."), 403
                flash("A manager or the owner must do that.", "warn")
                return redirect(url_for("home"))
            return f(*a, **k)
        return w
    return deco


def audit(action, detail=""):
    u = current_user()
    core.log(db(), u["id"] if u else None, action, detail)


@app.before_request
def gate():
    if request.endpoint in ("static",):
        return
    daily_backup()
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    if request.method == "POST":
        tok = request.form.get("csrf") or request.headers.get("X-CSRF")
        if not tok or not hmac.compare_digest(str(tok), str(session.get("csrf", ""))):
            abort(400, "Your session expired. Go back, refresh the page and try again.")
    has_users = q1("SELECT 1 FROM users LIMIT 1")
    if not has_users and request.endpoint != "setup":
        return redirect(url_for("setup"))
    if has_users and request.endpoint not in ("login", "setup") and not current_user():
        if request.path.startswith("/api/"):
            return jsonify(error="Please log in again."), 401
        return redirect(url_for("login"))
    u = current_user()
    if u:
        idle = idle_minutes(u)
        now = time.time()
        if idle > 0 and now - session.get("seen", now) > idle * 60 + 20:
            session.clear()             # a login left open on a shared till closes by itself
            if request.path.startswith("/api/"):
                return jsonify(error="This login was closed after sitting unused. Tap your name to carry on."), 401
            return redirect(url_for("login"))
        session["seen"] = now
    if has_users and request.method == "POST" and request.endpoint not in READONLY_OK and lic()["readonly"]:
        if request.path.startswith("/api/"):
            return jsonify(error=lic()["message"]), 403
        flash(lic()["message"], "bad")
        return redirect(same_site(request.referrer) or url_for("home"))
    if request.method == "POST" and request.endpoint not in ("report", "share_download", "send_reports", "quote"):
        db().execute("BEGIN IMMEDIATE")     # one change at a time: a check followed by a save cannot be overtaken by another till


@app.after_request
def harden(resp):
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                            "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'")
    if request.endpoint != "static":
        resp.headers["Cache-Control"] = "no-store"      # nothing is kept by the browser after logging out
    return resp


def same_site(url):
    """The address only if it points back into this app (never somewhere else on the internet)."""
    if not url:
        return None
    p = urlparse(url)
    if p.netloc and p.netloc != request.host:
        return None
    if not p.netloc and (not url.startswith("/") or url.startswith("//") or url.startswith("/\\")):
        return None
    return url


def owner_only(f):
    @wraps(f)
    def w(*a, **k):
        if not is_owner():
            if request.path.startswith("/api/"):
                return jsonify(error="Owner only."), 403
            flash("That page is for the owner only.", "warn")
            return redirect(url_for("home"))
        return f(*a, **k)
    return w


@app.context_processor
def ctx():
    has = q1("SELECT 1 FROM users LIMIT 1")
    _reg, _rate, _incl = core.vat_info(settings() if has else core.DEFAULTS)
    cu = current_user()
    return dict(mgr=bool(cu and cu["role"] in ("owner", "manager")), can=can, idle_seconds=int(idle_minutes(cu) * 60) if cu else 0,
                vat=dict(reg=_reg, rate=_rate, pct=f"{_rate * 100:g}", cost_incl=_incl,
                         price_note="incl. VAT" if _reg else "", cost_note=("incl. VAT" if _incl else "excl. VAT")),
                lic=lic() if has else licence.state({}, TODAY()), app_version=core.APP_VERSION, app_author=core.APP_AUTHOR, app_contact=core.APP_CONTACT,
                theme=request.args.get("look") if request.args.get("look") in ("a", "b", "c", "d") else (settings().get("theme", "d") if has else "d"),
                user=current_user(), owner=is_owner(), st=settings() if q1("SELECT 1 FROM users LIMIT 1") else core.DEFAULTS,
                csrf_token=session.get("csrf", ""), today=TODAY().isoformat(), payments=core.PAYMENTS)


@app.template_filter("money")
def money(v):
    try:
        return f"R {float(v):,.2f}"
    except (TypeError, ValueError):
        return ""


@app.template_filter("num")
def num(v):
    try:
        return f"{float(v):,.2f}"
    except (TypeError, ValueError):
        return ""


@app.template_filter("pct")
def pct(v):
    try:
        return f"{float(v) * 100:.1f}%"
    except (TypeError, ValueError):
        return ""


@app.template_filter("dmy")
def dmy(v):
    try:
        return dt.date.fromisoformat(str(v)[:10]).strftime("%d %b %Y")
    except ValueError:
        return v or ""


def slip_no(sale_id):
    return f"S{sale_id:06d}"


app.jinja_env.globals["slip_no"] = slip_no


def icon(name):
    from markupsafe import Markup
    name = "".join(ch for ch in str(name) if ch.isalnum() or ch == "-")
    return Markup(f'<svg class="ic" aria-hidden="true"><use href="{url_for("static", filename="icons.svg")}#{name}"></use></svg>')


app.jinja_env.globals["icon"] = icon


_owner_tries = {}
OWNER_TRIES, OWNER_LOCK_SECONDS = 5, 600


def owner_pw_locked():
    n, since = _owner_tries.get(current_user()["id"], (0, 0))
    return n >= OWNER_TRIES and time.time() - since < OWNER_LOCK_SECONDS


def check_owner_pw(pw, manager_ok=False):
    """The approver's record when the password is right: the owner's, or a manager's when manager_ok. Wrong guesses are
    counted per login and logged, so a password cannot be found by trying one after another at the till."""
    if not pw or not isinstance(pw, str):
        return None
    uid = current_user()["id"]
    if owner_pw_locked():
        return None
    for o in q("SELECT * FROM users WHERE role IN ('owner','manager') AND active=1 ORDER BY role DESC"):
        if check_password_hash(o["pw_hash"], pw):
            if o["role"] == "manager" and not manager_ok:      # a real manager password, just not enough here: not a guess
                g.pw_note = "Only the owner can allow this. A manager's password is not enough."
                return None
            _owner_tries.pop(uid, None)
            return o
    n, since = _owner_tries.get(uid, (0, 0))
    n = n + 1 if time.time() - since < OWNER_LOCK_SECONDS else 1
    _owner_tries[uid] = (n, time.time())
    audit("Wrong owner password", f"Wrong approval password typed at the till by {current_user()['name']} (attempt {n} of {OWNER_TRIES})")
    db().commit()
    return None


def owner_pw_message(pw):
    if owner_pw_locked():
        return "Too many wrong passwords. This login must wait 10 minutes before trying again. The owner has been told."
    if g.get("pw_note"):
        return g.pw_note
    return "Wrong password." if pw else "The owner or a manager must type their password for this."


def parse_date(v, default=None):
    try:
        d = dt.date.fromisoformat(str(v or "").strip())
    except ValueError:
        return default
    return d if 2000 <= d.year <= 2100 else default


def body():
    """The JSON a screen sent, always as a dictionary (anything else counts as empty)."""
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def rows_of(v):
    """A list of dictionaries, whatever was sent."""
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


# ------------------------------------------------------------------ setup / login
@app.route("/setup", methods=["GET", "POST"])
def setup():
    if q1("SELECT 1 FROM users LIMIT 1"):
        return redirect(url_for("login"))
    if request.method == "POST":
        name, username, pw = request.form.get("name", "").strip(), request.form.get("username", "").strip().lower(), request.form.get("password", "")
        if not name or not username or len(pw) < 8:
            flash("Fill in every box. The owner's password needs at least 8 characters.", "bad")
        elif pw != request.form.get("password2", ""):
            flash("The two passwords do not match.", "bad")
        else:
            c = db()
            c.execute("INSERT INTO users(name,username,pw_hash,role) VALUES(?,?,?,'owner')", (name, username, generate_password_hash(pw)))
            c.execute("UPDATE settings SET value=? WHERE key='shop_name'", (request.form.get("shop_name", "").strip() or "Parts Mall Potchefstroom",))
            c.commit()
            if request.form.get("demo"):
                import seed
                seed.load(c)
            core.log(c, 1, "Setup", "Owner account created")
            c.commit()
            flash("All set. Log in with the owner account you just made.", "good")
            return redirect(url_for("login"))
    return render_template("setup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """The profile screen: tap your name, type your PIN (or password), and you are in."""
    people = lambda: q("SELECT id, name, username, role, pin_hash IS NOT NULL AND pin_hash<>'' AS has_pin FROM users WHERE active=1"
                       " ORDER BY CASE role WHEN 'owner' THEN 2 WHEN 'manager' THEN 1 ELSE 0 END, name")
    if request.method == "POST":
        uname = request.form.get("username", "").strip().lower()[:60]
        tries, since = _failed_logins.get(uname, (0, 0))
        ip = request.remote_addr or "?"
        ip_tries, ip_since = _failed_ips.get(ip, (0, 0))
        if ip_tries >= 25 and time.time() - ip_since < 600:
            flash("Too many wrong tries from this device. Wait 10 minutes and try again.", "bad")
            return render_template("login.html", people=people(), pick=uname)
        if tries >= 5 and time.time() - since < 300:
            flash("Too many wrong tries for that name. Wait 5 minutes and try again.", "bad")
            return render_template("login.html", people=people(), pick=uname)
        u = q1("SELECT * FROM users WHERE username=? AND active=1", (uname,))
        pin, pw = request.form.get("pin", ""), request.form.get("password", "")
        good = False
        if u and pw:
            good = check_password_hash(u["pw_hash"], pw)
        elif u and pin and u["role"] != "owner" and u["pin_hash"]:      # the owner always signs in with the full password
            if u["pin_fails"] >= 10:      # a 4-digit PIN could be guessed by patient trying, so it switches itself off
                flash("This PIN is locked after too many wrong tries. Sign in with your password to unlock it.", "bad")
                return render_template("login.html", people=people(), pick=uname)
            good = check_password_hash(u["pin_hash"], pin)
            if not good:
                db().execute("UPDATE users SET pin_fails=pin_fails+1 WHERE id=?", (u["id"],))
                if u["pin_fails"] + 1 == 10:
                    core.log(db(), None, "PIN locked", f"10 wrong PIN tries for {u['name']}. The PIN works again after a password sign-in.")
                db().commit()
        if not good:
            _failed_logins[uname] = (tries + 1 if time.time() - since < 300 else 1, time.time())
            _failed_ips[ip] = (ip_tries + 1 if time.time() - ip_since < 600 else 1, time.time())
            if u and _failed_logins[uname][0] == 5:
                core.log(db(), None, "Wrong login password", f"5 wrong tries in a row for {u['name']}, from {ip}")
                db().commit()
            flash("Wrong PIN. Try again." if pin and not pw else "Wrong password. Try again.", "bad")
            return render_template("login.html", people=people(), pick=uname)
        _failed_logins.pop(uname, None)
        if u["pin_fails"]:
            db().execute("UPDATE users SET pin_fails=0 WHERE id=?", (u["id"],))
        session.clear()
        session["uid"] = u["id"]
        session["csrf"] = secrets.token_hex(16)
        session.permanent = True
        session["seen"] = time.time()
        core.log(db(), u["id"], "Login", f"from {ip}")
        db().commit()
        return redirect(url_for("home") if u["role"] == "owner" else url_for("sale"))
    return render_template("login.html", people=people(), pick="")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


def pin_problem(pin):
    if not (pin.isdigit() and len(pin) == 4):
        return "A PIN is exactly 4 digits."
    if pin in ("0000", "1111", "1234", "2222", "3333", "4444", "5555", "6666", "7777", "8888", "9999", "4321", "1212"):
        return "That PIN is too easy to guess. Choose another."
    return None


@app.route("/account", methods=["GET", "POST"])
def account():
    u = current_user()
    if request.method == "POST":
        f = request.form
        if not check_password_hash(u["pw_hash"], f.get("old", "")):
            flash("Your current password is wrong.", "bad")
        elif f.get("what") == "pin":
            pin = f.get("pin", "").strip()
            if u["role"] == "owner":
                flash("The owner signs in with the full password, not a PIN.", "warn")
            elif pin_problem(pin):
                flash(pin_problem(pin), "bad")
            else:
                db().execute("UPDATE users SET pin_fails=0, pin_hash=? WHERE id=?", (generate_password_hash(pin), u["id"]))
                audit("PIN changed")
                db().commit()
                flash("PIN changed.", "good")
        else:
            new = f.get("new", "")
            if len(new) < (8 if u["role"] == "owner" else 6):
                flash("The new password needs at least 6 characters (8 for an owner).", "bad")
            else:
                db().execute("UPDATE users SET pw_hash=? WHERE id=?", (generate_password_hash(new), u["id"]))
                audit("Password changed")
                db().commit()
                flash("Password changed.", "good")
        return redirect(url_for("account"))
    return render_template("account.html")


# ------------------------------------------------------------------ home
def notifications():
    c, st, t = db(), settings(), TODAY()
    out = []
    open_orders = q("SELECT o.*, s.name supplier, (SELECT COALESCE(SUM(qty-qty_received),0) FROM order_lines WHERE order_id=o.id) items"
                    " FROM orders o JOIN suppliers s ON s.id=o.supplier_id WHERE o.status IN ('Ordered','Part received') ORDER BY o.expected_date")
    for o in open_orders:
        exp = parse_date(o["expected_date"], t)
        link = url_for("order_view", oid=o["id"])
        if exp == t:
            out.append(dict(level="info", icon="truck", text=f"New stock expected from {o['supplier']} today ({o['items']} items, order #{o['id']})",
                            link=link, link_text="Receive it"))
        elif exp < t:
            days = (t - exp).days
            out.append(dict(level="bad", icon="clock", text=f"Late: stock from {o['supplier']} was expected {days} day{'s' if days != 1 else ''} ago "
                            f"({dmy(o['expected_date'])}, order #{o['id']})", link=link, link_text="Open order"))
        elif exp == t + dt.timedelta(days=1):
            out.append(dict(level="info", icon="box", text=f"Stock from {o['supplier']} is expected tomorrow (order #{o['id']})", link=link, link_text="View"))
    ss = reports.stock_summary(c, st)
    if ss["n_out"]:
        names = ", ".join(f"{r['name'].title()} ({r['brand']})" for r in ss["out"][:3])
        out.append(dict(level="bad", icon="alert", text=f"{ss['n_out']} part{'s are' if ss['n_out'] != 1 else ' is'} OUT of stock: {names}"
                        + ("…" if ss["n_out"] > 3 else ""), link=url_for("stock", status="low"), link_text="See list"))
    if ss["n_low"]:
        names = ", ".join(f"{r['name'].title()} ({r['brand']}, {r['stock']} left)" for r in ss["low"][:3])
        out.append(dict(level="warn", icon="alert", text=f"{ss['n_low']} part{'s are' if ss['n_low'] != 1 else ' is'} running low: {names}"
                        + ("…" if ss["n_low"] > 3 else ""), link=url_for("stock", status="low"), link_text="See list"))
    if ss["n_recount"]:
        out.append(dict(level="warn", icon="count", text=f"{ss['n_recount']} part(s) show less than zero in the system. They need a physical count.",
                        link=url_for("stock", status="low"), link_text="See list"))
    for td in q("SELECT * FROM todos WHERE done=0 AND due IS NOT NULL AND due<>'' AND due<=? ORDER BY due", (t.isoformat(),)):
        late = td["due"] < t.isoformat()
        out.append(dict(level="bad" if late else "info", icon="list", text=("Overdue to-do: " if late else "To-do due today: ") + td["text"],
                        link=None, link_text=None))
    if is_owner():
        s0, s1 = t.isoformat(), (t + dt.timedelta(days=1)).isoformat()
        k = reports.kpis(c, s0, s1)
        if k["n_returns"]:
            out.append(dict(level="info", icon="receipt", text=f"{k['n_returns']} return(s) today, R {k['refunds']:,.2f} refunded.",
                            link=url_for("returns_list"), link_text="See returns"))
        hold = q1("SELECT COUNT(*) FROM return_lines WHERE restock=0 AND faulty_status='Holding'")[0]
        if hold:
            out.append(dict(level="warn", icon="box", text=f"{hold} faulty returned item(s) are waiting: send them back to the supplier or write them off.",
                            link=url_for("returns_list") + "#faulty", link_text="Decide"))
        if k["below"]:
            out.append(dict(level="warn", icon="tag", text=f"{k['below']} sale line(s) today were below the allowed price.",
                            link=url_for("sales", day=s0), link_text="Review"))
    L = lic()
    if L["mode"] in ("grace", "readonly") or (L["mode"] in ("warn", "trial") and is_owner()):
        out.insert(0, dict(level="bad" if L["mode"] in ("grace", "readonly") else "warn", icon="lock", text=L["message"],
                           link=url_for("settings_page") + "#licence" if is_owner() else None, link_text="Enter key"))
    if is_owner():
        thin = core.search_parts(c, st, status="margin", per=1)[1]
        if thin:
            out.append(dict(level="warn", icon="tag", text=f"{thin} part(s) no longer make the profit target at their full selling price, usually because the cost went up. Review their prices.",
                            link=url_for("stock", status="margin"), link_text="Review prices"))
        if q1("SELECT COUNT(*) FROM parts WHERE active=1")[0] < 50:
            out.append(dict(level="info", icon="list", text="Few parts are in the app yet. Load the supplier's whole price list in one go instead of typing parts in.",
                            link=url_for("parts_import"), link_text="Load a parts list"))
        n_prob = q1("SELECT COUNT(*) FROM problems WHERE status='New'")[0]
        if n_prob:
            out.append(dict(level="warn", icon="alert", text=f"{n_prob} problem report(s) written by staff have not been sent to the developer yet.",
                            link=url_for("problem"), link_text="See and send"))
        if not st.get("report_password"):
            out.append(dict(level="info", icon="lock", text="Set a report password on Settings so staff can send you locked reports when you are away.",
                            link=url_for("settings_page") + "#security", link_text="Set it"))
        fresh = q1("SELECT COUNT(*) FROM parts WHERE reviewed=0 AND active=1")[0]
        if fresh:
            out.append(dict(level="warn", icon="tag", text=f"{fresh} part(s) were added by staff. Check their cost and selling prices.",
                            link=url_for("stock", status="new"), link_text="Check them"))
        held = q1("SELECT COUNT(*) FROM audit WHERE action='Cost change held' AND ts>=?", ((t - dt.timedelta(days=14)).isoformat(),))[0]
        if held:
            out.append(dict(level="warn", icon="alert", text=f"{held} large cost-price change(s) entered by staff were not applied. Check them and change the cost yourself if they are right.",
                            link=url_for("activity", what="Cost change held"), link_text="See them"))
        wrong = q1("SELECT COUNT(*) FROM audit WHERE action IN ('Wrong owner password','Wrong login password') AND ts>=?", ((t - dt.timedelta(days=2)).isoformat(),))[0]
        if wrong:
            out.append(dict(level="bad", icon="lock", text=f"{wrong} wrong-password warning(s) in the last two days. Someone may be guessing passwords.",
                            link=url_for("activity", what="Wrong"), link_text="See them"))
        u = update_state()
        if u["due"]:
            out.append(dict(level="info", icon="cog", text=f"This system was last updated {u['months']} months ago ({dmy(u['last'].isoformat())}). "
                            f"Ask the developer, {core.APP_AUTHOR}, for its 6-month update.", link=url_for("settings_page") + "#updates", link_text="Request update"))
    if is_owner() and st.get("share_data") == "1":
        last = parse_date(st.get("share_last") or st.get("share_since"))
        if last and (t - last).days >= 30:
            out.append(dict(level="info", icon="download", text="The monthly data file for the developer is due.",
                            link=url_for("settings_page") + "#share", link_text="Create it"))
    if fnum(st.get("demo", 0)):
        out.append(dict(level="info", icon="flask", text="You are looking at SAMPLE data. Delete it on the Settings page before real use.",
                        link=url_for("settings_page") if is_owner() else None, link_text="Settings"))
    return out


@app.route("/")
def home():
    t = TODAY()
    s0, s1 = t.isoformat(), (t + dt.timedelta(days=1)).isoformat()
    todos = q("SELECT t.*, u.name creator, d.name doer FROM todos t LEFT JOIN users u ON u.id=t.created_by LEFT JOIN users d ON d.id=t.done_by"
              " WHERE t.done=0 OR t.done_at>=? ORDER BY t.done, CASE WHEN t.due IS NULL OR t.due='' THEN 1 ELSE 0 END, t.due, t.id DESC",
              ((t - dt.timedelta(days=2)).isoformat(),))
    mine = q1("SELECT COUNT(DISTINCT s.id) n, COALESCE(SUM(l.qty*l.price),0) v FROM sales s JOIN sale_lines l ON l.sale_id=s.id"
              " WHERE s.voided=0 AND s.ts>=? AND s.ts<? AND s.user_id=?", (s0, s1, current_user()["id"]))
    k = reports.kpis(db(), s0, s1)
    ms = reports.month_start(t)
    mk = reports.kpis(db(), ms.isoformat(), reports.add_months(ms, 1).isoformat())
    return render_template("home.html", notes=notifications(), todos=todos, mine=mine, k=k, mk=mk, nav="home")


@app.post("/todo/add")
def todo_add():
    text = request.form.get("text", "").strip()
    if text:
        due = parse_date(request.form.get("due"))
        db().execute("INSERT INTO todos(text,due,created_by,created_at) VALUES(?,?,?,?)",
                     (text[:200], due.isoformat() if due else None, current_user()["id"], NOW()))
        db().commit()
    return redirect(url_for("home"))


@app.post("/todo/<int:tid>/<action>")
def todo_action(tid, action):
    if action == "toggle":
        t = q1("SELECT * FROM todos WHERE id=?", (tid,))
        if t:
            if t["done"]:
                db().execute("UPDATE todos SET done=0, done_by=NULL, done_at=NULL WHERE id=?", (tid,))
            else:
                db().execute("UPDATE todos SET done=1, done_by=?, done_at=? WHERE id=?", (current_user()["id"], NOW(), tid))
    elif action == "delete":
        t = q1("SELECT * FROM todos WHERE id=?", (tid,))
        if t and (is_owner() or t["created_by"] == current_user()["id"]):
            db().execute("DELETE FROM todos WHERE id=?", (tid,))
    db().commit()
    return redirect(url_for("home"))


# ------------------------------------------------------------------ part sale
@app.route("/sale")
def sale():
    return render_template("sale.html", nav="sale", policy=settings()["below_target_policy"],
                           categories=[r[0] for r in q("SELECT DISTINCT category FROM parts WHERE active=1 AND category<>'' ORDER BY 1")],
                           brands=[r[0] for r in q("SELECT DISTINCT brand FROM parts WHERE active=1 AND brand<>'' ORDER BY 1")])


@app.get("/api/options")
def api_options():
    make, model = request.args.get("make", ""), request.args.get("model", "")
    makes = [r[0] for r in q("SELECT DISTINCT make FROM fitment WHERE make<>'' ORDER BY 1")]
    models = [r[0] for r in q("SELECT DISTINCT model FROM fitment WHERE make=? ORDER BY 1", (make,))] if make else []
    engines = [r[0] for r in q("SELECT DISTINCT engine FROM fitment WHERE make=? AND model=? AND engine<>'' ORDER BY 1", (make, model))] if make and model else []
    return jsonify(makes=makes, models=models, engines=engines)


PUBLIC = ("alts", "id", "part_number", "name", "brand", "factory_number", "category", "cost", "cost_net", "cost_floor", "vat", "price", "lowest", "stock", "on_order", "status",
          "tracked", "reorder_level", "shelf", "supplier", "interchange_group")
slim = lambda p: {k: p[k] for k in PUBLIC}


@app.get("/api/parts")
def api_parts():
    a = request.args
    page = min(max(1, inum(a.get("page", 1), 1)), 100000)
    per = 15 if a.get("per") != "8" else 8
    rows, total = core.search_parts(db(), settings(), a.get("q", ""), a.get("mode", "all"), a.get("make", ""), a.get("model", ""),
                                    a.get("engine", ""), a.get("brand", ""), a.get("category", ""), page=page, per=per)
    return jsonify(rows=[slim(r) for r in rows], total=total, page=page, per=per)


@app.get("/api/part/<int:pid>")
def api_part(pid):
    p = core.get_part(db(), settings(), pid)
    if not p:
        return jsonify(error="Part not found"), 404
    fits = [dict(r) for r in q("SELECT make, model, engine FROM fitment WHERE part_number=? ORDER BY make, model, engine", (p["part_number"],))]
    return jsonify(part=slim(p), compatible=[slim(r) for r in core.compatible(db(), settings(), p)], fits=fits)


@app.post("/api/miss")
def api_miss():
    d = body()
    pid = d.get("part_id")
    query = str(d.get("query") or "").strip()[:60]
    pid = inum(pid) or None
    if pid and not q1("SELECT 1 FROM parts WHERE id=?", (pid,)):
        pid = None
    if pid or len(query) >= 3:
        db().execute("INSERT INTO misses(ts,part_id,query,user_id) VALUES(?,?,?,?)", (NOW(), pid, "" if pid else query, current_user()["id"]))
        db().commit()
    return jsonify(ok=True)


@app.post("/api/sale")
def api_sale():
    d = body()
    c, st, u = db(), settings(), current_user()
    if licence.hard_stop(st, TODAY()):
        return jsonify(error=lic()["message"] or "The licence for this app has ended. Enter a new key on Settings."), 403
    lines = []
    for ln in rows_of(d.get("lines"))[:101]:
        p = core.get_part(c, st, inum(ln.get("part_id"), 0))
        qty, price = inum(ln.get("qty"), 0), round(fnum(ln.get("price"), -1), 2)
        if not p or not p["active"] or qty <= 0 or price < 0:
            return jsonify(error="A line in the cart is not valid. Remove it and add it again."), 400
        if qty > 10000 or price > 1_000_000 or (p["price"] > 0 and price > p["price"] * 20):
            return jsonify(error=f"{p['name'].title()}: quantity {qty} at R {price:,.2f} looks like a typing mistake. Remove the line and add it again."), 400
        lines.append((p, qty, price, core.price_flag(price, p["cost_floor"], p["lowest"])))
    if not lines:
        return jsonify(error="The cart is empty."), 400
    if len(lines) > 100:
        return jsonify(error="That is too many lines for one sale. Split it into two sales."), 400
    token = str(d.get("token") or "")[:64] or None
    if token:   # the same sale sent twice (double click, slow network) is recorded once
        dup = q1("SELECT s.id, (SELECT SUM(qty*price) FROM sale_lines WHERE sale_id=s.id) total FROM sales s WHERE s.token=?", (token,))
        if dup:
            return jsonify(ok=True, sale_id=dup["id"], slip=slip_no(dup["id"]), total=dup["total"] or 0)
    if not d.get("confirmed"):      # things that are allowed but are usually a slip of the finger: ask once before saving
        odd = []
        for p, qty, price, flag in lines:
            label = f"{p['name'].title()} ({p['brand']})" if p["brand"] else p["name"].title()
            if p["price"] > 0 and price > p["price"] * 1.5:
                odd.append(f"{label}: R {price:,.2f} each is far above the normal price of R {p['price']:,.2f}.")
            if qty >= 10:
                odd.append(f"{label}: the quantity is {qty}.")
            if p["tracked"] and qty > max(p["stock"], 0):
                odd.append(f"{label}: selling {qty}, but the system shows {max(p['stock'], 0)} in stock.")
        last = q1("SELECT id, ts FROM sales WHERE user_id=? AND voided=0 ORDER BY id DESC LIMIT 1", (u["id"],))
        if last and (dt.datetime.now() - dt.datetime.strptime(last["ts"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 120:
            prev = sorted((r["part_id"], r["qty"], round(r["price"], 2)) for r in q("SELECT part_id, qty, price FROM sale_lines WHERE sale_id=?", (last["id"],)))
            if prev == sorted((p["id"], qty, price) for p, qty, price, _ in lines):
                odd.append(f"You recorded exactly this sale a moment ago ({slip_no(last['id'])}). Record it again only if the customer really bought it twice.")
        if odd:
            return jsonify(error="Check before recording.", need="confirm", warnings=odd[:8]), 409
    payment = d.get("payment") if isinstance(d.get("payment"), str) and d.get("payment") in core.PAYMENTS else "Cash"
    reason = str(d.get("reason") or "").strip()[:200]
    below_cost = any(f == "BELOW COST" for *_, f in lines)
    below_target = any(f == "BELOW TARGET" for *_, f in lines)
    approver = None
    if u["role"] != "owner":
        if below_cost:                                   # only the owner can allow a sale below cost
            approver = check_owner_pw(d.get("owner_password"))
            if not approver:
                return jsonify(error="Selling below cost needs the owner's password." if not d.get("owner_password") else owner_pw_message(d.get("owner_password")),
                               need="owner_password"), 403
        elif below_target and u["role"] == "assistant":  # a manager may give the extra discount themselves
            if st["below_target_policy"] == "password":
                approver = check_owner_pw(d.get("owner_password"), manager_ok=True)
                if not approver:
                    return jsonify(error="This discount needs a manager's or the owner's password." if not d.get("owner_password") else owner_pw_message(d.get("owner_password")),
                                   need="owner_password"), 403
            elif not reason:
                return jsonify(error="Type the reason for the extra discount.", need="reason"), 400
    ts = NOW()
    try:
        sid = c.execute("INSERT INTO sales(ts,user_id,payment,customer,reason,approved_by,token) VALUES(?,?,?,?,?,?,?)",
                        (ts, u["id"], payment, str(d.get("customer") or "").strip()[:80], reason, approver["id"] if approver else None, token)).lastrowid
    except sqlite3.IntegrityError:
        c.rollback()
        dup = q1("SELECT id FROM sales WHERE token=?", (token,))
        return jsonify(ok=True, sale_id=dup["id"], slip=slip_no(dup["id"]), total=0)
    total = 0
    for p, qty, price, flag in lines:
        c.execute("INSERT INTO sale_lines(sale_id,part_id,qty,price,full_price,cost,flag,vat) VALUES(?,?,?,?,?,?,?,?)",
                  (sid, p["id"], qty, price, p["price"], p["cost_net"], flag, p["vat"]))
        if p["tracked"]:
            core.move(c, p["id"], -qty, "sale", f"sale:{sid}", u["id"], ts)
        total += qty * price
    vehicle = " ".join(str(d.get("vehicle") or "").upper().split())[:60]
    if len(vehicle) >= 3:       # "Accent G4FC": the shop's own catalogue grows with every sale, so the next search for that car finds the part
        for p, *_ in lines:
            if not c.execute("SELECT 1 FROM fitment WHERE part_number=? AND make='' AND model='' AND engine=?", (p["part_number"], vehicle)).fetchone():
                c.execute("INSERT INTO fitment(part_number,make,model,engine) VALUES(?,?,?,?)", (p["part_number"], "", "", vehicle))
    flags = ", ".join(sorted({f for *_, f in lines if f != "OK"}))
    core.log(c, u["id"], "Sale", f"{slip_no(sid)} R {total:,.2f}" + (f" [{flags}]" if flags else ""))
    c.commit()
    seen, uncounted = set(), []
    for p, qty, price, flag in lines:
        if not p["tracked"] and p["id"] not in seen:
            seen.add(p["id"])
            uncounted.append(dict(id=p["id"], part_number=p["part_number"], name=p["name"], brand=p["brand"]))
    return jsonify(ok=True, sale_id=sid, slip=slip_no(sid), total=total, uncounted=uncounted)


@app.post("/api/shelf_count")
def api_shelf_count():
    """First count of a part, typed in by whoever just sold it. Recounts of already-counted parts stay owner-only."""
    c, u, done = db(), current_user(), 0
    for row in rows_of(body().get("counts"))[:100]:
        p = core.get_part(c, settings(), inum(row.get("part_id"), 0))
        left = inum(row.get("left"), -1)
        if not p or left < 0 or left > 100000 or (p["tracked"] and not can("stock")):
            continue
        core.move(c, p["id"], left - (p["stock"] if p["tracked"] else 0), "count", "Counted after a sale", u["id"])
        c.execute("UPDATE parts SET tracked=1 WHERE id=?", (p["id"],))
        core.log(c, u["id"], "Stock counted", f"{p['part_number']} {p['brand']}: {left} left on the shelf (first count, after a sale)")
        done += 1
    c.commit()
    return jsonify(ok=True, counted=done)


@app.post("/api/match_lines")
def api_match_lines():
    """Turns lines pasted from a supplier invoice (part number, quantity, cost) into order lines."""
    import re
    text = str(body().get("text") or "")[:60000]
    matched, unmatched = [], []
    for raw in text.splitlines()[:400]:
        line = raw.strip()
        if not line:
            continue
        line2 = re.sub(r"(\d),(\d{2})(?!\d)", r"\1.\2", line)      # 12,50 means 12.50
        bits = [b for b in re.split(r"[\t;,|]+|\s{2,}", line2) if b.strip()]
        if len(bits) < 3:
            bits = line2.split()
        pn = core.norm(bits[0])
        nums = []
        for b in bits[1:]:
            v = fnum(b.replace("R", "").replace(" ", "").replace(",", "."), None) if isinstance(b, str) else None
            if v is not None and v >= 0:
                nums.append((v, "." in b or "," in b))
        qty = next((int(v) for v, dec in nums if not dec and 0 < v <= 100000 and v == int(v)), 1)
        costs = [v for v, dec in nums if dec] or [v for v, dec in nums[1:]]
        cost = round(min(costs[-1], 10_000_000), 2) if costs else None
        if len(pn) < 3:
            unmatched.append(dict(line=line[:120], why="No part number found on this line"))
            continue
        found = [core.decorate(r, settings()) for r in q(core.PARTS_SQL + " WHERE p.active=1 AND " + core._n("p.part_number") + "=?", (pn,))]
        if not found:
            found = [core.decorate(r, settings()) for r in q(core.PARTS_SQL + " WHERE p.active=1 AND " + core._n("p.factory_number") + "=?", (pn,))]
        if len(found) == 1:
            matched.append(dict(part=slim(found[0]), qty=qty, unit_cost=cost if cost is not None else found[0]["cost"]))
        elif not found:
            unmatched.append(dict(line=line[:120], why="Not in the parts list yet. Add it with 'Add a new part'."))
        else:
            unmatched.append(dict(line=line[:120], why="More than one brand has this number. Search for it and pick the brand."))
    return jsonify(matched=matched, unmatched=unmatched)


# ------------------------------------------------------------------ sales list
@app.route("/sales")
def sales():
    slip = "".join(ch for ch in request.args.get("slip", "") if ch.isdigit())[:9]
    if slip:
        if q1("SELECT 1 FROM sales WHERE id=?", (int(slip),)):
            return redirect(url_for("sale_view", sid=int(slip)))
        flash("No slip with that number was found.", "warn")
    day = parse_date(request.args.get("day"), TODAY())
    s0, s1 = day.isoformat(), (day + dt.timedelta(days=1)).isoformat()
    where, a = "s.ts>=? AND s.ts<?", [s0, s1]
    if not is_owner():
        where += " AND s.user_id=?"
        a.append(current_user()["id"])
    rows = q("SELECT s.*, u.name seller, (SELECT SUM(qty*price) FROM sale_lines WHERE sale_id=s.id) total,"
             " (SELECT SUM(qty) FROM sale_lines WHERE sale_id=s.id) units,"
             " (SELECT COUNT(*) FROM sale_lines WHERE sale_id=s.id AND flag<>'OK') below"
             f" FROM sales s JOIN users u ON u.id=s.user_id WHERE {where} ORDER BY s.ts DESC", a)
    return render_template("sales.html", nav="sales", rows=rows, day=day, prev=(day - dt.timedelta(days=1)).isoformat(),
                           next=(day + dt.timedelta(days=1)).isoformat(), pay=reports.by_payment(db(), s0, s1) if is_owner() else [],
                           k=reports.kpis(db(), s0, s1) if is_owner() else None)


def load_sale(sid):
    s = q1("SELECT s.*, u.name seller, a.name approver, v.name voider FROM sales s JOIN users u ON u.id=s.user_id"
           " LEFT JOIN users a ON a.id=s.approved_by LEFT JOIN users v ON v.id=s.voided_by WHERE s.id=?", (sid,))
    if not s:
        abort(404)
    lines = q("SELECT l.*, p.part_number, p.name, p.brand, p.tracked,"
              " COALESCE((SELECT SUM(rl.qty) FROM return_lines rl WHERE rl.sale_line_id=l.id),0) returned"
              " FROM sale_lines l JOIN parts p ON p.id=l.part_id WHERE l.sale_id=? ORDER BY l.id", (sid,))
    return s, lines


@app.route("/sales/<int:sid>")
def sale_view(sid):
    s, lines = load_sale(sid)
    rets = q("SELECT r.*, u.name who, (SELECT SUM(qty*price) FROM return_lines WHERE return_id=r.id) total FROM returns r JOIN users u ON u.id=r.user_id"
             " WHERE r.sale_id=? ORDER BY r.id", (sid,))
    old = return_too_old(s)
    return render_template("slip.html", nav="sales", s=s, lines=lines, total=sum(l["qty"] * l["price"] for l in lines), rets=rets,
                           vat_total=sum(l["qty"] * l["price"] * l["vat"] / (1 + l["vat"]) for l in lines), too_old=old,
                           can_return=not s["voided"] and any(l["qty"] > l["returned"] for l in lines),
                           need_pw=(settings()["returns_need_owner"] == "1" or old) and not can("approve"))


def return_too_old(s):
    """True when a sale is older than the shop's return period (those refunds always need a manager or the owner)."""
    days = inum(settings().get("return_days"), 30)
    return days > 0 and (TODAY() - dt.date.fromisoformat(s["ts"][:10])).days > days


@app.post("/sales/<int:sid>/return")
def sale_return(sid):
    """A customer brings something back: refund it, and put it back on the shelf or set it aside as faulty."""
    s, lines = load_sale(sid)
    c, u, f = db(), current_user(), request.form
    back = url_for("sale_view", sid=sid) + "#return"
    if s["voided"]:
        flash("That sale was cancelled, so there is nothing to return.", "warn")
        return redirect(back)
    picks = []
    for l in lines:
        n = min(max(inum(f.get(f"ret_{l['id']}"), 0), 0), l["qty"] - l["returned"])
        if n > 0:
            picks.append((l, n, 0 if f.get(f"cond_{l['id']}") == "faulty" else 1))
    reason = f.get("reason", "").strip()[:200]
    method = f.get("refund_method") if f.get("refund_method") in core.PAYMENTS else "Cash"
    if not picks:
        flash("Type how many of each item came back.", "bad")
        return redirect(back)
    if not reason:
        flash("Type the reason for the return.", "bad")
        return redirect(back)
    approver = None
    if not can("approve") and (settings()["returns_need_owner"] == "1" or return_too_old(s)):
        approver = check_owner_pw(f.get("owner_password"), manager_ok=True)
        if not approver:
            flash("This refund needs a manager or the owner to type their password." if not f.get("owner_password") else owner_pw_message(f.get("owner_password")), "bad")
            return redirect(back)
    rid = c.execute("INSERT INTO returns(ts,sale_id,user_id,approved_by,refund_method,reason) VALUES(?,?,?,?,?,?)",
                    (NOW(), sid, u["id"], approver["id"] if approver else None, method, reason)).lastrowid
    total = 0
    for l, n, restock in picks:
        c.execute("INSERT INTO return_lines(return_id,sale_line_id,part_id,qty,price,cost,vat,restock,faulty_status) VALUES(?,?,?,?,?,?,?,?,?)",
                  (rid, l["id"], l["part_id"], n, l["price"], l["cost"], l["vat"], restock, "" if restock else "Holding"))
        if restock and l["tracked"]:
            core.move(c, l["part_id"], n, "return", f"return:{rid}", u["id"])
        total += n * l["price"]
    audit("Return", f"R{rid:06d} against {slip_no(sid)}: R {total:,.2f} refunded by {method}. {reason}")
    c.commit()
    flash(f"Return recorded. Refund the customer R {total:,.2f} by {method}.", "good")
    return redirect(url_for("return_view", rid=rid))


@app.route("/returns")
def returns_list():
    """Record a return: find the sale by slip number, part or customer, then open it. Also lists past returns."""
    term = request.args.get("q", "").strip()[:60]
    found = None
    if term:
        digits = "".join(ch for ch in term if ch.isdigit())
        if term.upper().startswith("S") and digits and len(digits) <= 9 and q1("SELECT 1 FROM sales WHERE id=?", (int(digits),)):
            return redirect(url_for("sale_view", sid=int(digits)) + "#return")
        like = f"%{core.norm(term)}%"
        since = (TODAY() - dt.timedelta(days=inum(request.args.get("days"), 120))).isoformat()
        found = q("SELECT s.id, s.ts, s.customer, s.voided, u.name seller, p.part_number, p.name, p.brand, l.qty, l.price,"
                  " COALESCE((SELECT SUM(rl.qty) FROM return_lines rl WHERE rl.sale_line_id=l.id),0) returned"
                  " FROM sale_lines l JOIN sales s ON s.id=l.sale_id JOIN parts p ON p.id=l.part_id JOIN users u ON u.id=s.user_id"
                  f" WHERE s.ts>=? AND s.voided=0 AND ({core._n('p.part_number')} LIKE ? OR {core._n('p.name')} LIKE ? OR {core._n('s.customer')} LIKE ?"
                  " OR CAST(s.id AS TEXT)=?) ORDER BY s.ts DESC LIMIT 60", (since, like, like, like, digits or "-"))
    where, a = "1=1", []
    if not can("approve"):
        where, a = "r.user_id=?", [current_user()["id"]]
    rows = q("SELECT r.*, u.name who, ap.name approver, (SELECT SUM(qty*price) FROM return_lines WHERE return_id=r.id) total,"
             " (SELECT SUM(qty) FROM return_lines WHERE return_id=r.id) units, (SELECT COUNT(*) FROM return_lines WHERE return_id=r.id AND restock=0) faulty"
             f" FROM returns r JOIN users u ON u.id=r.user_id LEFT JOIN users ap ON ap.id=r.approved_by WHERE {where} ORDER BY r.id DESC LIMIT 100", a)
    faulty = q("SELECT l.*, r.ts, r.reason, p.part_number, p.name, p.brand, sp.name supplier FROM return_lines l JOIN returns r ON r.id=l.return_id"
               " JOIN parts p ON p.id=l.part_id LEFT JOIN suppliers sp ON sp.id=p.supplier_id WHERE l.restock=0 ORDER BY (l.faulty_status='Holding') DESC, l.id DESC LIMIT 200")
    return render_template("returns.html", nav="returns", rows=rows, faulty=faulty, term=term, found=found)


@app.route("/returns/<int:rid>")
def return_view(rid):
    r = q1("SELECT r.*, u.name who, ap.name approver FROM returns r JOIN users u ON u.id=r.user_id LEFT JOIN users ap ON ap.id=r.approved_by WHERE r.id=?", (rid,))
    if not r:
        abort(404)
    lines = q("SELECT l.*, p.part_number, p.name, p.brand FROM return_lines l JOIN parts p ON p.id=l.part_id WHERE l.return_id=? ORDER BY l.id", (rid,))
    return render_template("return_slip.html", nav="sales", r=r, lines=lines, total=sum(l["qty"] * l["price"] for l in lines),
                           vat_total=sum(l["qty"] * l["price"] * l["vat"] / (1 + l["vat"]) for l in lines))


@app.post("/returns/faulty/<int:lid>")
@needs("stock")
def faulty_update(lid):
    status = request.form.get("status")
    l = q1("SELECT l.*, p.part_number, p.brand FROM return_lines l JOIN parts p ON p.id=l.part_id WHERE l.id=? AND l.restock=0", (lid,))
    if l and status in ("Holding", "Sent to supplier", "Written off"):
        db().execute("UPDATE return_lines SET faulty_status=? WHERE id=?", (status, lid))
        audit("Faulty item updated", f"{l['part_number']} {l['brand']} x{l['qty']}: {status}")
        db().commit()
    return redirect(url_for("returns_list") + "#faulty")


@app.post("/sales/<int:sid>/void")
@needs("void")
def sale_void(sid):
    s, lines = load_sale(sid)
    reason = request.form.get("reason", "").strip()
    if q1("SELECT 1 FROM returns WHERE sale_id=?", (sid,)):
        flash("Items from this sale were already returned, so the whole sale cannot be cancelled. Return the remaining items instead.", "warn")
    elif s["voided"]:
        flash("That sale was already cancelled.", "warn")
    elif not reason:
        flash("Type a reason to cancel a sale.", "bad")
    else:
        c = db()
        for m in q("SELECT * FROM stock_moves WHERE ref=? AND kind='sale'", (f"sale:{sid}",)):
            core.move(c, m["part_id"], -m["qty"], "void", f"sale:{sid}", current_user()["id"])
        moved = {m["part_id"] for m in q("SELECT part_id FROM stock_moves WHERE ref=? AND kind='sale'", (f"sale:{sid}",))}
        for l in lines:     # sold before the part was first counted: that count left this item out, and now it is back on the shelf
            if l["tracked"] and l["part_id"] not in moved:
                core.move(c, l["part_id"], l["qty"], "void", f"sale:{sid}", current_user()["id"])
        c.execute("UPDATE sales SET voided=1, void_reason=?, voided_by=?, voided_at=? WHERE id=?", (reason[:200], current_user()["id"], NOW(), sid))
        audit("Sale cancelled", f"{slip_no(sid)}: {reason}")
        c.commit()
        flash(f"Sale {slip_no(sid)} cancelled and the stock put back.", "good")
    return redirect(url_for("sale_view", sid=sid))


@app.post("/sales/<int:sid>/payment")
@needs("void")
def sale_payment(sid):
    s, _ = load_sale(sid)
    new = request.form.get("payment")
    if new in core.PAYMENTS and new != s["payment"] and not s["voided"]:
        db().execute("UPDATE sales SET payment=? WHERE id=?", (new, sid))
        audit("Payment method changed", f"{slip_no(sid)}: {s['payment']} to {new}")
        db().commit()
        flash(f"Slip {slip_no(sid)} is now marked as paid by {new}.", "good")
    return redirect(url_for("sale_view", sid=sid))


@app.post("/quote")
def quote():
    """A printable quote from what is in the cart. Nothing is saved and no stock moves."""
    import json
    try:
        cart = json.loads(request.form.get("cart", "[]"))
    except ValueError:
        cart = []
    lines = []
    for ln in rows_of(cart)[:100]:
        p = core.get_part(db(), settings(), inum(ln.get("part_id"), 0))
        qty, price = inum(ln.get("qty"), 0), round(fnum(ln.get("price"), -1), 2)
        if p and 0 < qty <= 10000 and 0 <= price <= 1_000_000:
            lines.append(dict(p, qty=qty, charge=price))
    if not lines:
        flash("Add something to the cart first.", "warn")
        return redirect(url_for("sale"))
    total = sum(l["qty"] * l["charge"] for l in lines)
    v = core.sale_vat(settings())
    return render_template("quote.html", nav="sale", lines=lines, total=total, vat_total=total * v / (1 + v), vat_rate=v,
                           customer=request.form.get("customer", "").strip()[:80], valid=(TODAY() + dt.timedelta(days=7)).isoformat())


# ------------------------------------------------------------------ protected reports that any staff member can fetch
def encrypt_xlsx(data, password):
    """An Excel file that asks for the password before it opens (real encryption, not a 'protected sheet')."""
    from msoffcrypto.format.ooxml import OOXMLFile
    out = io.BytesIO()
    OOXMLFile(io.BytesIO(data)).encrypt(password, out)
    return out.getvalue()


@app.route("/send-reports", methods=["GET", "POST"])
def send_reports():
    """Staff can fetch the owner report and the accountant pack to send on, but only locked with the password the
    owner chose. They never see what is inside."""
    t = TODAY()
    ms = reports.month_start(t)
    pw = settings().get("report_password", "")
    if request.method == "POST":
        d0, d1 = parse_date(request.form.get("start")), parse_date(request.form.get("end"))
        kind = request.form.get("kind")
        if not pw:
            flash("The owner has not set a report password yet, so reports cannot be downloaded here.", "warn")
        elif not d0 or not d1 or d1 < d0 or (d1 - d0).days > 800:
            flash("Choose a start date and an end date (at most two years apart).", "bad")
        else:
            s0, s1 = d0.isoformat(), (d1 + dt.timedelta(days=1)).isoformat()
            name = f"{settings()['shop_name'].replace(' ', '-')}-{d0.isoformat()}-to-{d1.isoformat()}"
            who = current_user()["name"]
            if kind == "pdf":
                data = reports.build_pdf(db(), s0, s1, pw, who)
                audit("Locked owner report downloaded", f"{d0.isoformat()} to {d1.isoformat()}")
                db().commit()
                return send_file(io.BytesIO(data), as_attachment=True, download_name=f"Owner-report-{name}-LOCKED.pdf", mimetype="application/pdf")
            try:
                data = encrypt_xlsx(reports.build_xlsx(db(), s0, s1), pw)
            except ImportError:
                flash('The part that locks Excel files is not installed. Close the app, double-click "1 Install (first time only)" once, and start it again.', "bad")
                return redirect(url_for("send_reports"))
            audit("Locked accountant pack downloaded", f"{d0.isoformat()} to {d1.isoformat()}")
            db().commit()
            return send_file(io.BytesIO(data), as_attachment=True, download_name=f"Accountant-pack-{name}-LOCKED.xlsx")
        return redirect(url_for("send_reports"))
    last_s = reports.add_months(ms, -1)
    return render_template("send_reports.html", nav="send", ready=bool(pw), this_s=ms.isoformat(), this_e=t.isoformat(), last_s=last_s.isoformat(),
                           last_e=(ms - dt.timedelta(days=1)).isoformat(), two_s=reports.add_months(ms, -2).isoformat())


# ------------------------------------------------------------------ stock / parts
@app.route("/stock")
def stock():
    a = request.args
    page = min(max(1, inum(a.get("page"), 1)), 100000)
    rows, total = core.search_parts(db(), settings(), a.get("q", ""), "all", brand=a.get("brand", ""), category=a.get("category", ""),
                                    status=a.get("status", ""), page=page, per=100)
    ss = reports.stock_summary(db(), settings(), sample=0)
    args = {k: a.get(k) for k in ("q", "category", "status") if a.get(k)}
    return render_template("stock.html", nav="stock", rows=rows, total=total, ss=ss, f=a, page=page, pages=max(1, -(-total // 100)), args=args,
                           categories=[r[0] for r in q("SELECT DISTINCT category FROM parts WHERE active=1 AND category<>'' ORDER BY 1")])


def save_fitment(c, part_number, text):
    c.execute("DELETE FROM fitment WHERE part_number=?", (part_number,))
    for line in (text or "").splitlines():
        bits = [b.strip().upper() for b in line.split(",")]
        if len(bits) >= 2 and bits[0] and bits[1]:
            c.execute("INSERT INTO fitment(part_number,make,model,engine) VALUES(?,?,?,?)",
                      (part_number, bits[0], bits[1], ", ".join(bits[2:]) if len(bits) > 2 else ""))


def new_part_problem(d):
    """Why a new part's prices are not acceptable, or None. Staff cannot create a part priced below the shop's target
    margin, otherwise a cheap 'new' part could be used to get around the discount rules."""
    st = settings()
    floor = core.cost_floor(d["cost"], st)
    if d["price"] <= 0:
        return "Type the selling price."
    if d["price"] < floor - 0.005:
        return f"The selling price does not cover the cost. With VAT it needs to be at least R {floor:,.2f}."
    if d["cost"] > 1_000_000 or d["price"] > 1_000_000:
        return "A price above R 1,000,000 looks like a typing mistake."
    if not can("stock"):
        margin = min(fnum(st["target_margin"]), 0.95)
        need = round(core.net_cost(d["cost"], st) / (1 - margin) * (1 + core.sale_vat(st)), 2)
        if d["price"] < need - 0.005:
            return f"A new part must keep the shop's profit target: the selling price needs to be at least R {need:,.2f}. Ask a manager or the owner if it should be lower."
    return None


def part_oddities(d, old=None):
    """Prices that are allowed but look like a slip of the finger. The person is asked to confirm them once."""
    floor, odd = core.cost_floor(d["cost"], settings()), []
    if d["cost"] <= 0:
        odd.append("The cost price is zero.")
    elif d["price"] > floor * 5:
        odd.append(f"The selling price (R {d['price']:,.2f}) is more than five times what the part costs (R {d['cost']:,.2f}). Check for an extra digit.")
    if d["cost"] > 20000:
        odd.append(f"The cost price is R {d['cost']:,.2f}. That is unusually high for one part.")
    if old and old["cost"] > 0 and d["cost"] > 0 and not 1 / 3 <= d["cost"] / old["cost"] <= 3:
        odd.append(f"The cost price changes from R {old['cost']:,.2f} to R {d['cost']:,.2f}.")
    if old and old["price"] > 0 and not 1 / 3 <= d["price"] / old["price"] <= 3:
        odd.append(f"The selling price changes from R {old['price']:,.2f} to R {d['price']:,.2f}.")
    return odd


def same_part(part_number, brand, exclude=0):
    """A part that is really the same one: the number matches once dashes and spaces are ignored, and the brand matches."""
    return q1(f"SELECT * FROM parts WHERE {core._n('part_number')}=? AND UPPER(brand)=? AND id<>?", (core.norm(part_number), brand.upper(), exclude or 0))


def store_new_part(d):
    """Adds a part, or brings back one that was removed earlier. Returns (part id, None) or (None, why not)."""
    c = db()
    twin = same_part(d["part_number"], d["brand"])
    if twin and twin["active"]:
        return None, f"That part is already in the list as {twin['part_number']} {twin['brand']}. Search for it instead."
    row = dict(d, added_by=current_user()["id"], reviewed=1 if can("stock") else 0)
    if twin:        # removed earlier: bring it back with the new details and its old history
        c.execute("UPDATE parts SET name=:name,factory_number=:factory_number,category=:category,supplier_id=:supplier_id,cost=:cost,price=:price,"
                  "reorder_level=:reorder_level,shelf=:shelf,reviewed=:reviewed,active=1 WHERE id=:id", dict(row, id=twin["id"]))
        pid = twin["id"]
        audit("Part brought back", f"{twin['part_number']} {twin['brand']}: cost {d['cost']:.2f}, price {d['price']:.2f}")
    else:
        pid = c.execute("INSERT INTO parts(part_number,name,brand,factory_number,interchange_group,category,supplier_id,cost,price,reorder_level,shelf,added_by,reviewed)"
                        " VALUES(:part_number,:name,:brand,:factory_number,:interchange_group,:category,:supplier_id,:cost,:price,:reorder_level,:shelf,:added_by,:reviewed)", row).lastrowid
        audit("Part added", f"{d['part_number']} {d['brand']}: cost {d['cost']:.2f}, price {d['price']:.2f}")
    save_alts(c, d)
    return pid, None


def save_alts(c, d):
    """Alternative part numbers belong to the part number, so every brand of it gets the same list."""
    if d.get("alt_numbers") is None:
        return
    me = core.norm(d["part_number"])
    stored = core.alt_store(",".join(x for x in core.alt_list(d["alt_numbers"]) if x != me))
    c.execute(f"UPDATE parts SET alt_numbers=? WHERE {core._n('part_number')}=?", (stored, me))


def part_from_form(f):
    t = lambda k, n: str(f.get(k) or "").replace("\x00", "").strip()[:n]
    return dict(part_number=t("part_number", 40).upper(), name=t("name", 80).upper(), brand=t("brand", 30).upper(),
                factory_number=t("factory_number", 40).upper(), interchange_group=t("interchange_group", 40).upper(),
                category=t("category", 30).title(), supplier_id=inum(f.get("supplier_id"), 0) or None,
                cost=round(min(max(fnum(f.get("cost")), 0), 10_000_000), 2), price=round(min(max(fnum(f.get("price")), 0), 10_000_000), 2),
                reorder_level=min(max(inum(f.get("reorder_level"), 2), 0), 100000), shelf=str(f.get("shelf") or "").strip()[:20],
                alt_numbers=t("alt_numbers", 400) if f.get("alt_numbers") is not None else None)


@app.route("/parts/new", methods=["GET", "POST"])
@app.route("/parts/<int:pid>", methods=["GET", "POST"])
def part_form(pid=None):
    c, st = db(), settings()
    part = core.get_part(c, st, pid) if pid else None
    if pid and not part:
        abort(404)
    ask_sure = False
    if request.method == "POST":
        if pid and not can("stock"):
            flash("Only a manager or the owner can change a part.", "warn")
            return redirect(url_for("stock"))
        d = part_from_form(request.form)
        odd = part_oddities(d, part if pid else None)
        twin = same_part(d["part_number"], d["brand"], pid) if pid else None
        if not d["part_number"] or not d["name"]:
            flash("Part number and part name are needed.", "bad")
        elif new_part_problem(d):
            flash(new_part_problem(d), "bad")
        elif twin:
            flash(f"Another part already has that number and brand ({twin['part_number']} {twin['brand']}).", "bad")
        elif odd and request.form.get("sure") != "1":
            flash("Please check: " + " ".join(odd) + " If it is right, tick the box next to Save and save again.", "warn")
            ask_sure = True
        else:
            err = None
            if pid:
                c.execute("UPDATE parts SET part_number=:part_number,name=:name,brand=:brand,factory_number=:factory_number,"
                          "category=:category,supplier_id=:supplier_id,cost=:cost,price=:price,"
                          "reorder_level=:reorder_level,shelf=:shelf,reviewed=1 WHERE id=:id", {**d, "id": pid})
                save_alts(c, d)
                if (part["cost"], part["price"]) != (d["cost"], d["price"]):
                    audit("Price changed", f"{d['part_number']} {d['brand']}: cost {part['cost']:.2f} to {d['cost']:.2f}, price {part['price']:.2f} to {d['price']:.2f}")
            else:
                pid, err = store_new_part(d)
            if err:
                flash(err, "bad")
            else:
                save_fitment(c, d["part_number"], request.form.get("fitment", ""))
                c.commit()
                flash("Part saved.", "good")
                return redirect(url_for("stock", q=d["part_number"]))
        part = {**(part or {}), **d, "alts": ", ".join(core.alt_list(d.get("alt_numbers") or ""))}
    fit = "\n".join(", ".join(x for x in (r["make"], r["model"], r["engine"]) if x)
                    for r in q("SELECT * FROM fitment WHERE part_number=? ORDER BY make, model", (part["part_number"],))) if part else ""
    if request.method == "POST":
        fit = request.form.get("fitment", fit)
    moves = q("SELECT m.*, u.name who FROM stock_moves m LEFT JOIN users u ON u.id=m.user_id WHERE m.part_id=? ORDER BY m.id DESC LIMIT 30", (pid,)) if pid else []
    return render_template("part_form.html", nav="stock", part=part, pid=pid, fit=fit, moves=moves, ask_sure=ask_sure,
                           suppliers=q("SELECT * FROM suppliers WHERE active=1 ORDER BY name"),
                           categories=[r[0] for r in q("SELECT DISTINCT category FROM parts WHERE category<>'' ORDER BY 1")],
                           brands=[r[0] for r in q("SELECT DISTINCT brand FROM parts WHERE brand<>'' ORDER BY 1")])


def suggest_price(cost, st):
    """A selling price that keeps the shop's profit target, rounded up to the next R 5. Used when no price is typed."""
    import math
    if cost <= 0:
        return 0.0
    margin = min(fnum(st["target_margin"]), 0.95)
    p = core.net_cost(cost, st) / (1 - margin) * (1 + core.sale_vat(st))
    return float(math.ceil(p / 5 - 1e-9) * 5)


@app.post("/api/part_quick")
def api_part_quick():
    raw = body()
    d = part_from_form(raw)
    if d["price"] <= 0 and d["cost"] > 0:       # no selling price typed: the app works it out from the cost
        d["price"] = suggest_price(d["cost"], settings())
    if not d["part_number"] or not d["name"]:
        return jsonify(error="Part number and part name are needed."), 400
    problem = new_part_problem(d)
    if problem:
        return jsonify(error=problem), 400
    odd = part_oddities(d)
    if odd and not raw.get("confirmed"):
        return jsonify(error="Check the prices.", need="confirm", warnings=odd), 409
    pid, err = store_new_part(d)
    if err:
        return jsonify(error=err), 400
    db().commit()
    return jsonify(part=slim(core.get_part(db(), settings(), pid)))


@app.post("/parts/reviewed")
@owner_only
def parts_reviewed():
    n = db().execute("UPDATE parts SET reviewed=1 WHERE reviewed=0").rowcount
    audit("Staff-added parts checked", f"{n} part(s) marked as checked by the owner")
    db().commit()
    flash(f"{n} part(s) marked as checked.", "good")
    return redirect(url_for("stock"))


@app.post("/parts/<int:pid>/count")
@needs("stock")
def part_count(pid):
    p = core.get_part(db(), settings(), pid)
    counted = inum(request.form.get("counted"), -1)
    if not p or counted < 0 or counted > 1_000_000:
        flash("Type the number you counted.", "bad")
    else:
        diff = counted - (p["stock"] if p["tracked"] else 0)
        core.move(db(), pid, diff, "count", request.form.get("note", "").strip()[:80], current_user()["id"])
        db().execute("UPDATE parts SET tracked=1 WHERE id=?", (pid,))
        was = p["stock"] if p["tracked"] else "not counted"
        audit("Stock counted", f"{p['part_number']} {p['brand']}: system {was} → counted {counted}")
        db().commit()
        flash(f"Stock for {p['part_number']} {p['brand']} set to {counted}.", "good")
    return redirect(same_site(request.form.get("next")) or url_for("part_form", pid=pid))


@app.post("/parts/<int:pid>/remove")
@needs("stock")
def part_remove(pid):
    p = core.get_part(db(), settings(), pid)
    on_order = p and q1("SELECT o.id FROM order_lines l JOIN orders o ON o.id=l.order_id WHERE l.part_id=? AND o.status IN ('Ordered','Part received') AND l.qty>l.qty_received", (pid,))
    if on_order:
        flash(f"This part is still expected on supplier order #{on_order['id']}. Receive or close that order first, then remove the part.", "warn")
        return redirect(url_for("part_form", pid=pid))
    if p and p["tracked"] and p["stock"] > 0:
        flash(f"The system shows {p['stock']} of this part in stock. If they are really gone, set the stock to 0 first (I counted: 0), then remove the part.", "warn")
        return redirect(url_for("part_form", pid=pid))
    if p:
        db().execute("UPDATE parts SET active=0 WHERE id=?", (pid,))
        audit("Part removed", f"{p['part_number']} {p['brand']}")
        db().commit()
        flash("Part removed from the lists. Its past sales are kept.", "good")
    return redirect(url_for("stock"))


IMPORT_COLS = ["Part number", "Part name", "Brand", "Factory number", "Alternative part numbers", "Category", "Cost price", "Selling price", "Reorder level", "Shelf",
               "Fits (cars / engines)"]
# Words suppliers use in their price lists, so their file can be loaded as it is, without retyping the headings.
GUESS = {"Part number": ("part number", "part no", "partno", "part#", "part nr", "item code", "item no", "stock code", "code", "article", "sku", "oem number", "oem no"),
         "Part name": ("part name", "description", "desc", "item description", "item name", "name", "product", "part description"),
         "Brand": ("brand", "make", "manufacturer", "mfr", "supplier brand"),
         "Factory number": ("factory number", "f.number", "f number", "factory no", "manufacturer number", "mfr no", "supplier code"),
         "Alternative part numbers": ("alternative", "alternatives", "alt part", "interchange", "cross reference", "superseded", "replaces"),
         "Category": ("category", "group", "product group", "class", "type"),
         "Cost price": ("cost price", "cost", "dealer price", "dealer", "nett", "net price", "your price", "trade price", "trade"),
         "Selling price": ("selling price", "retail", "retail price", "list price", "rrp", "sell price", "price incl", "selling"),
         "Reorder level": ("reorder", "min stock", "minimum"),
         "Shelf": ("shelf", "bin", "location"),
         "Fits (cars / engines)": ("application", "applications", "fits", "fitment", "vehicle", "vehicles", "model", "engine", "car")}


def read_table(path):
    """Rows from an Excel (.xlsx) or CSV file, as lists of text."""
    if path.lower().endswith(".csv"):
        import csv
        raw = open(path, "rb").read()
        text = raw.decode("utf-8-sig", errors="replace") if raw[:3] == b"\xef\xbb\xbf" or b"\x00" not in raw else raw.decode("utf-16", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    best = max(wb.worksheets, key=lambda w: w.max_row or 0)
    out = []
    for r in best.iter_rows(values_only=True):
        out.append(["" if v is None else (str(int(v)) if isinstance(v, float) and v.is_integer() and abs(v) > 99999 else str(v)).strip() for v in r])
    return out


def find_header(rows):
    """The heading row (suppliers often put a logo or a title above it) and a best guess of which column is what."""
    best, at = {}, 0
    for n, r in enumerate(rows[:25]):
        low = [re.sub(r"[^a-z0-9#. ]", " ", c.lower()).strip() for c in r]
        got = {}
        for field, words in GUESS.items():
            for w in words:                     # exact heading first, then a heading that contains the word
                hit = next((k for k, h in enumerate(low) if h == w and k not in got.values()), None)
                if hit is None:
                    hit = next((k for k, h in enumerate(low) if w in h and k not in got.values()), None)
                if hit is not None:
                    got[field] = hit
                    break
        if len(got) > len(best):
            best, at = got, n
    return at, best


def num_text(v):
    v = str(v).replace("R", "").replace(" ", "").replace("\u00a0", "")
    if "," in v and "." not in v:
        v = v.replace(",", ".")
    return fnum(v.replace(",", ""))


@app.route("/parts/import", methods=["GET", "POST"])
@owner_only
def parts_import():
    """Load a supplier's price list or catalogue as it is (Excel or CSV): the app finds the columns, the owner checks them."""
    import re as _re
    pending = os.path.join(core.DATA, "import-pending")
    result = preview = None
    if request.method == "POST" and request.form.get("step") != "go":
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Choose the file first.", "bad")
            return redirect(url_for("parts_import"))
        ext = ".csv" if f.filename.lower().endswith((".csv", ".txt")) else ".xlsx"
        for old in (pending + ".csv", pending + ".xlsx"):
            if os.path.exists(old):
                os.remove(old)
        f.save(pending + ext)
        try:
            rows = read_table(pending + ext)
        except Exception:
            flash("That file could not be read. Save it as an Excel workbook (.xlsx) or as CSV and try again. An old .xls file must be opened in Excel and saved as .xlsx first.", "bad")
            return redirect(url_for("parts_import"))
        at, guess = find_header(rows)
        head = rows[at] if rows else []
        preview = dict(ext=ext, head=[(k, h or f"Column {k + 1}") for k, h in enumerate(head)], guess=guess, sample=rows[at + 1:at + 7],
                       total=sum(1 for r in rows[at + 1:] if any(r)), header_row=at,
                       one_price=("Cost price" in guess) != ("Selling price" in guess))
    elif request.method == "POST":
        ext = request.form.get("ext") if request.form.get("ext") in (".csv", ".xlsx") else ".xlsx"
        if not os.path.exists(pending + ext):
            flash("Upload the file again.", "bad")
            return redirect(url_for("parts_import"))
        rows = read_table(pending + ext)
        at = inum(request.form.get("header_row"), 0)
        ix = {fld: inum(request.form.get("col_" + str(n)), -1) for n, fld in enumerate(IMPORT_COLS)}
        ix = {k: v for k, v in ix.items() if v >= 0}
        if "Part number" not in ix or "Part name" not in ix:
            flash("Choose which column holds the part number and which holds the name.", "bad")
            return redirect(url_for("parts_import"))
        price_is = request.form.get("price_is", "cost")
        markup_on = request.form.get("auto_price") == "1"
        overwrite = request.form.get("overwrite") == "1"
        brand_all = request.form.get("brand_all", "").strip().upper()[:30]
        sup = inum(request.form.get("supplier_id"), 0) or None
        st, c = settings(), db()
        get = lambda r, n: (r[ix[n]] if n in ix and ix[n] < len(r) else "")
        added = updated = skipped = noprice = fits = 0
        for r in rows[at + 1:]:
            pn = core.norm(get(r, "Part number")).upper() if False else _re.sub(r"\s+", "", str(get(r, "Part number"))).upper()[:40]
            name = str(get(r, "Part name")).strip().upper()[:80]
            if not pn or not name or not _re.search(r"[0-9A-Z]", pn):
                skipped += 1 if any(r) else 0
                continue
            cost, price = round(num_text(get(r, "Cost price")), 2), round(num_text(get(r, "Selling price")), 2)
            if price_is == "selling" and "Cost price" in ix and "Selling price" not in ix:
                cost, price = 0.0, cost
            if (price <= 0 or markup_on) and cost > 0:
                price = suggest_price(cost, st)
            if not (0 <= cost <= 1_000_000 and 0 <= price <= 1_000_000):
                skipped += 1
                continue
            d = dict(part_number=pn, name=name, brand=(str(get(r, "Brand")).strip().upper() or brand_all)[:30], factory_number=str(get(r, "Factory number")).strip().upper()[:40],
                     interchange_group="", alt_numbers=str(get(r, "Alternative part numbers"))[:400], category=str(get(r, "Category")).strip().title()[:30],
                     cost=cost, price=price, reorder_level=min(max(inum(get(r, "Reorder level"), 2), 0), 100000), shelf=str(get(r, "Shelf")).strip()[:20], supplier_id=sup)
            if d["price"] <= 0 or d["price"] < core.cost_floor(d["cost"], st) - 0.005:
                noprice += 1
            ex = c.execute(f"SELECT id FROM parts WHERE {core._n('part_number')}=? AND UPPER(brand)=?", (core.norm(pn), d["brand"])).fetchone()
            if ex:
                if overwrite:
                    c.execute("UPDATE parts SET name=:name,cost=CASE WHEN :cost>0 THEN :cost ELSE cost END,price=CASE WHEN :price>0 THEN :price ELSE price END,"
                              "category=CASE WHEN :category<>'' THEN :category ELSE category END,active=1 WHERE id=:id", {**d, "id": ex["id"]})
                    updated += 1
                else:
                    skipped += 1
            else:
                c.execute("INSERT INTO parts(part_number,name,brand,factory_number,interchange_group,category,supplier_id,cost,price,reorder_level,shelf)"
                          " VALUES(:part_number,:name,:brand,:factory_number,:interchange_group,:category,:supplier_id,:cost,:price,:reorder_level,:shelf)", d)
                added += 1
            if d["alt_numbers"].strip():
                save_alts(c, d)
            for veh in [" ".join(v.split()) for v in str(get(r, "Fits (cars / engines)")).upper().replace(";", "/").replace("\n", "/").split("/")][:30]:
                if len(veh) >= 3 and not c.execute("SELECT 1 FROM fitment WHERE part_number=? AND make='' AND model='' AND engine=?", (pn, veh[:60])).fetchone():
                    c.execute("INSERT INTO fitment(part_number,make,model,engine) VALUES(?,?,?,?)", (pn, "", "", veh[:60]))
                    fits += 1
        audit("Parts imported", f"{added} added, {updated} updated, {fits} car/engine links from a supplier list")
        c.commit()
        os.remove(pending + ext)
        result = dict(added=added, updated=updated, skipped=skipped, fits=fits, noprice=noprice)
    sups = q("SELECT id, name FROM suppliers WHERE active=1 ORDER BY name")
    return render_template("import.html", nav="stock", cols=IMPORT_COLS, result=result, preview=preview, suppliers=sups,
                           margin=round(fnum(settings()["target_margin"]) * 100))


@app.route("/parts/template.xlsx")
@owner_only
def parts_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Parts"
    ws.append(IMPORT_COLS)
    ws.append(["2510003010", "WATER PUMP", "OEM", "AT-25100-03010", "2510003011", "Cooling", 300, 520, 2, "A3"])
    f2 = wb.create_sheet("Fitment")
    f2.append(["Part number", "Make", "Model", "Engine"])
    f2.append(["2510003010", "HYUNDAI", "I10", "I10 11 G4LA 1.2"])
    for s in (ws, f2):
        for cell in s[1]:
            cell.font = Font(name="Arial", bold=True)
        for col in "ABCDEFGHIJ":
            s.column_dimensions[col].width = 18
        for cell in s["A"]:
            cell.number_format = "@"
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return send_file(out, as_attachment=True, download_name="parts-import-template.xlsx")


# ------------------------------------------------------------------ suppliers / orders
SUP_FIELDS = (("name", 80), ("contact", 80), ("phone", 40), ("email", 80), ("vat_number", 30), ("address", 160), ("account_no", 40), ("terms", 60), ("notes", 200))


def supplier_from(f):
    d = {k: str(f.get(k) or "").strip()[:n] for k, n in SUP_FIELDS}
    d["lead_days"] = min(max(inum(f.get("lead_days"), 2), 0), 365)
    return d


@app.route("/suppliers", methods=["GET", "POST"])
def suppliers():
    if request.method == "POST":
        d = supplier_from(request.form)
        sid = inum(request.form.get("id"), 0)
        twin = q1("SELECT id FROM suppliers WHERE UPPER(name)=? AND active=1 AND id<>?", (d["name"].upper(), sid))
        if not d["name"]:
            flash("The supplier needs a name.", "bad")
        elif twin:
            flash("A supplier with that name is already in the list.", "bad")
        else:
            if sid:
                db().execute("UPDATE suppliers SET name=:name,contact=:contact,phone=:phone,email=:email,vat_number=:vat_number,address=:address,"
                             "account_no=:account_no,terms=:terms,notes=:notes,lead_days=:lead_days WHERE id=:id", dict(d, id=sid))
                audit("Supplier changed", d["name"])
            else:
                db().execute("INSERT INTO suppliers(name,contact,phone,email,vat_number,address,account_no,terms,notes,lead_days)"
                             " VALUES(:name,:contact,:phone,:email,:vat_number,:address,:account_no,:terms,:notes,:lead_days)", d)
                audit("Supplier added", d["name"] + (f", VAT no. {d['vat_number']}" if d["vat_number"] else ""))
            db().commit()
            flash("Supplier saved.", "good")
        return redirect(url_for("suppliers"))
    rows = q("SELECT s.*, (SELECT COUNT(*) FROM orders WHERE supplier_id=s.id AND status IN ('Ordered','Part received')) open_orders,"
             " (SELECT COUNT(*) FROM orders WHERE supplier_id=s.id) all_orders,"
             " (SELECT MIN(expected_date) FROM orders WHERE supplier_id=s.id AND status IN ('Ordered','Part received')) next_due,"
             " (SELECT COALESCE(SUM((l.qty_received-l.qty_returned)*l.unit_cost),0) FROM order_lines l JOIN orders o ON o.id=l.order_id WHERE o.supplier_id=s.id) spent"
             " FROM suppliers s WHERE s.active=1 ORDER BY s.name")
    edit = q1("SELECT * FROM suppliers WHERE id=?", (inum(request.args.get("edit"), 0),))
    return render_template("suppliers.html", nav="suppliers", rows=rows, edit=edit)


@app.post("/api/supplier_quick")
def api_supplier_quick():
    d = supplier_from(body())
    if not d["name"]:
        return jsonify(error="Type the supplier's name."), 400
    twin = q1("SELECT id, name FROM suppliers WHERE UPPER(name)=? AND active=1", (d["name"].upper(),))
    if twin:
        return jsonify(id=twin["id"], name=twin["name"], lead_days=2)
    sid = db().execute("INSERT INTO suppliers(name,contact,phone,email,vat_number,address,account_no,terms,notes,lead_days)"
                       " VALUES(:name,:contact,:phone,:email,:vat_number,:address,:account_no,:terms,:notes,:lead_days)", d).lastrowid
    audit("Supplier added", d["name"] + (f", VAT no. {d['vat_number']}" if d["vat_number"] else ""))
    db().commit()
    return jsonify(id=sid, name=d["name"], lead_days=d["lead_days"])


@app.route("/orders")
def orders():
    show = request.args.get("show", "open")
    where = "o.status IN ('Ordered','Part received')" if show == "open" else "1=1"
    rows = q("SELECT o.*, s.name supplier, u.name creator, (SELECT COUNT(*) FROM order_lines WHERE order_id=o.id) n_lines,"
             " (SELECT COALESCE(SUM(qty),0) FROM order_lines WHERE order_id=o.id) units,"
             " (SELECT COALESCE(SUM(qty_received),0) FROM order_lines WHERE order_id=o.id) got,"
             " (SELECT COALESCE(SUM(qty*unit_cost),0) FROM order_lines WHERE order_id=o.id) value"
             f" FROM orders o JOIN suppliers s ON s.id=o.supplier_id LEFT JOIN users u ON u.id=o.created_by WHERE {where}"
             " ORDER BY CASE WHEN o.status IN ('Ordered','Part received') THEN 0 ELSE 1 END, o.expected_date DESC LIMIT 300")
    if show == "open":
        rows = sorted(rows, key=lambda r: r["expected_date"])
    return render_template("orders.html", nav="orders", rows=rows, show=show)


@app.route("/orders/new")
def order_new():
    if not q1("SELECT 1 FROM suppliers WHERE active=1 LIMIT 1"):   # an empty shop can still receive stock straight away
        db().execute("INSERT INTO suppliers(name,lead_days,notes) VALUES('Parts Mall',2,'Main supplier')")
        db().commit()
    sups = q("SELECT * FROM suppliers WHERE active=1 ORDER BY name")
    return render_template("order_form.html", nav="orders", suppliers=sups, arrived=bool(request.args.get("arrived")),
                           categories=[r[0] for r in q("SELECT DISTINCT category FROM parts WHERE category<>'' ORDER BY 1")],
                           brands=[r[0] for r in q("SELECT DISTINCT brand FROM parts WHERE brand<>'' ORDER BY 1")])


@app.post("/api/order")
def api_order():
    d = body()
    c = db()
    if licence.hard_stop(settings(), TODAY()):
        return jsonify(error=lic()["message"] or "The licence for this app has ended. Enter a new key on Settings."), 403
    sup = q1("SELECT * FROM suppliers WHERE id=? AND active=1", (inum(d.get("supplier_id"), 0),))
    now = bool(d.get("receive_now"))
    exp = parse_date(d.get("expected_date"), TODAY() if now else None)
    od = parse_date(d.get("order_date"), TODAY())
    if not sup:
        return jsonify(error="Choose the supplier."), 400
    if not exp:
        return jsonify(error="Choose the date the stock is expected."), 400
    lines = []
    for ln in rows_of(d.get("lines"))[:500]:
        p = q1("SELECT id FROM parts WHERE id=?", (inum(ln.get("part_id"), 0),))
        qty = inum(ln.get("qty"), 0)
        if not p or qty <= 0:
            return jsonify(error="Every line needs a part and a quantity above zero."), 400
        cost = round(max(fnum(ln.get("unit_cost")), 0), 2)
        if qty > 10000 or cost > 1_000_000:
            return jsonify(error=f"A quantity of {qty} at R {cost:,.2f} each looks like a typing mistake. Fix that line."), 400
        lines.append((p["id"], qty, cost))
    if not lines:
        return jsonify(error="Add at least one part to the order."), 400
    inv_no = str(d.get("invoice_no") or "").strip()[:60]
    if not d.get("confirmed"):
        st, odd = settings(), []
        for pid, qty, cost in lines:
            p = core.get_part(c, st, pid)
            label = f"{p['name'].title()} ({p['brand']})" if p["brand"] else p["name"].title()
            if qty >= 100:
                odd.append(f"{label}: the quantity is {qty}.")
            if p["cost"] > 0 and cost > 0 and not 1 / 3 <= cost / p["cost"] <= 3:
                odd.append(f"{label}: cost R {cost:,.2f} each, but it normally costs R {p['cost']:,.2f}.")
            elif cost > 0 and p["price"] > 0 and core.cost_floor(cost, st) > p["price"] + 0.005:
                odd.append(f"{label}: at a cost of R {cost:,.2f} the selling price of R {p['price']:,.2f} no longer covers it.")
            elif cost == 0:
                odd.append(f"{label}: no cost price was typed.")
        total = sum(qty * cost for _, qty, cost in lines)
        typed = fnum(d.get("invoice_total"), 0)
        if typed > 0:
            reg, rate, incl = core.vat_info(st)
            other = total / (1 + rate) if incl else total * (1 + rate)
            if abs(typed - total) > 1 and abs(typed - other) > 1:
                odd.append(f"The lines add up to R {total:,.2f} (R {other:,.2f} {'before' if incl else 'with'} VAT), but the invoice total you typed is R {typed:,.2f}.")
        if now and inv_no and q1("SELECT 1 FROM orders WHERE supplier_id=? AND invoice_no=? AND status<>'Cancelled'", (sup["id"], inv_no)):
            odd.append(f"Invoice {inv_no} from {sup['name']} was already captured. Capturing it again would double the stock.")
        if not now and exp < od:
            odd.append("The expected date is before the order date.")
        if odd:
            return jsonify(error="Check before saving.", need="confirm", warnings=odd[:10]), 409
    oid = c.execute("INSERT INTO orders(supplier_id,order_date,expected_date,notes,created_by) VALUES(?,?,?,?,?)",
                    (sup["id"], od.isoformat(), exp.isoformat(), str(d.get("notes") or "").strip()[:300], current_user()["id"])).lastrowid
    for pid, qty, cost in lines:
        c.execute("INSERT INTO order_lines(order_id,part_id,qty,unit_cost,qty_received) VALUES(?,?,?,?,?)", (oid, pid, qty, cost, qty if now else 0))
        if now:
            core.move(c, pid, qty, "receive", f"order:{oid}", current_user()["id"])
            old = c.execute("SELECT cost, part_number, brand FROM parts WHERE id=?", (pid,)).fetchone()
            c.execute("UPDATE parts SET tracked=1, active=1 WHERE id=?", (pid,))
            apply_cost(c, pid, f"{old['part_number']} {old['brand']}", old["cost"], cost, oid)
    if now:
        c.execute("UPDATE orders SET status='Received', received_date=?, invoice_no=? WHERE id=?",
                  (TODAY().isoformat(), inv_no, oid))
        audit("Stock received", f"Order #{oid} from {sup['name']}: {sum(l[1] for l in lines)} items (entered on arrival)")
    else:
        audit("Order logged", f"#{oid} {sup['name']}, {len(lines)} lines, expected {exp.isoformat()}")
    c.commit()
    return jsonify(ok=True, order_id=oid)


def apply_cost(c, pid, label, old, new, oid):
    """A delivery can change a part's cost price. A big drop entered by an assistant is held for the owner instead,
    because a lower cost also lowers the price the part may be sold for."""
    if new <= 0 or abs(new - old) <= 0.005:
        return
    if not can("stock") and old > 0 and not 0.9 <= new / old <= 1.5:     # staff: small changes only, in either direction
        core.log(c, current_user()["id"], "Cost change held", f"{label}: {old:.2f} to {new:.2f} on order #{oid}. Not applied: a manager or the owner must change the cost on the part.")
        return
    c.execute("UPDATE parts SET cost=? WHERE id=?", (new, pid))
    core.log(c, current_user()["id"], "Cost updated", f"{label}: {old:.2f} to {new:.2f} (order #{oid})")


def load_order(oid):
    o = q1("SELECT o.*, s.name supplier, s.phone, u.name creator FROM orders o JOIN suppliers s ON s.id=o.supplier_id"
           " LEFT JOIN users u ON u.id=o.created_by WHERE o.id=?", (oid,))
    if not o:
        abort(404)
    lines = q("SELECT l.*, p.part_number, p.name, p.brand, p.cost FROM order_lines l JOIN parts p ON p.id=l.part_id WHERE l.order_id=? ORDER BY l.id", (oid,))
    return o, lines


@app.route("/orders/<int:oid>")
def order_view(oid):
    o, lines = load_order(oid)
    return render_template("order_view.html", nav="orders", o=o, lines=lines, value=sum(l["qty"] * l["unit_cost"] for l in lines))


@app.post("/orders/<int:oid>/receive")
def order_receive(oid):
    o, lines = load_order(oid)
    if o["status"] not in core.OPEN_STATUSES:
        flash("That order is already closed.", "warn")
        return redirect(url_for("order_view", oid=oid))
    c, got = db(), 0
    for l in lines:
        n = inum(request.form.get(f"recv_{l['id']}"), 0)
        n = max(0, min(n, l["qty"] - l["qty_received"]))
        if n:
            core.move(c, l["part_id"], n, "receive", f"order:{oid}", current_user()["id"])
            c.execute("UPDATE order_lines SET qty_received=qty_received+? WHERE id=?", (n, l["id"]))
            c.execute("UPDATE parts SET tracked=1, active=1 WHERE id=?", (l["part_id"],))
            apply_cost(c, l["part_id"], f"{l['part_number']} {l['brand']}", l["cost"], l["unit_cost"], oid)
            got += n
    if not got:
        flash("Nothing was received. Type how many of each part arrived.", "warn")
        return redirect(url_for("order_view", oid=oid))
    left = c.execute("SELECT COALESCE(SUM(qty-qty_received),0) FROM order_lines WHERE order_id=?", (oid,)).fetchone()[0]
    inv = request.form.get("invoice_no", "").strip()[:60] or o["invoice_no"]
    c.execute("UPDATE orders SET status=?, received_date=?, invoice_no=? WHERE id=?", ("Received" if left == 0 else "Part received", TODAY().isoformat(), inv, oid))
    audit("Stock received", f"Order #{oid} from {o['supplier']}: {got} items" + ("" if left == 0 else f", {left} still outstanding"))
    c.commit()
    flash(f"{got} items added to stock." + ("" if left == 0 else f" {left} still to come."), "good")
    return redirect(url_for("order_view", oid=oid))


@app.post("/orders/<int:oid>/sendback")
@needs("stock")
def order_sendback(oid):
    """Goods going back to the supplier, or a delivery that was typed in wrongly: takes them out of stock and off the purchases."""
    o, lines = load_order(oid)
    reason = request.form.get("reason", "").strip()[:120]
    c, n_back = db(), 0
    if not reason:
        flash("Choose or type the reason.", "bad")
        return redirect(url_for("order_view", oid=oid))
    for l in lines:
        n = min(max(inum(request.form.get(f"back_{l['id']}"), 0), 0), l["qty_received"] - l["qty_returned"])
        if n:
            c.execute("UPDATE order_lines SET qty_returned=qty_returned+? WHERE id=?", (n, l["id"]))
            core.move(c, l["part_id"], -n, "supplier_return", f"order:{oid}", current_user()["id"])
            n_back += n
    if not n_back:
        flash("Type how many of each part are going back.", "warn")
    else:
        audit("Sent back to supplier", f"Order #{oid} from {o['supplier']}: {n_back} item(s). {reason}")
        c.commit()
        flash(f"{n_back} item(s) taken out of stock and off this delivery.", "good")
    return redirect(url_for("order_view", oid=oid))


@app.route("/stocktake", methods=["GET", "POST"])
@needs("stock")
def stocktake():
    """Count many parts in one go: filter to a shelf or category, type what is there, save."""
    c, st, a = db(), settings(), request.args
    if request.method == "POST":
        done = 0
        for key, val in request.form.items():
            if not key.startswith("count_") or val.strip() == "":
                continue
            p = core.get_part(c, st, inum(key[6:], 0))
            counted = inum(val, -1)
            if not p or counted < 0 or counted > 100000:
                continue
            was = p["stock"] if p["tracked"] else None
            if was == counted:
                continue
            core.move(c, p["id"], counted - (was or 0), "count", "Stock-take", current_user()["id"])
            c.execute("UPDATE parts SET tracked=1 WHERE id=?", (p["id"],))
            core.log(c, current_user()["id"], "Stock counted", f"{p['part_number']} {p['brand']}: system {'not counted' if was is None else was}, counted {counted} (stock-take)")
            done += 1
        c.commit()
        flash(f"{done} part(s) updated from the count." if done else "Nothing was changed.", "good" if done else "info")
        return redirect(request.full_path.rstrip("?"))
    where, args = ["p.active=1"], []
    if a.get("category"):
        where.append("p.category=?")
        args.append(a.get("category"))
    if a.get("shelf"):
        where.append("UPPER(p.shelf)=?")
        args.append(a.get("shelf").strip().upper())
    if a.get("q"):
        like = f"%{core.norm(a.get('q'))}%"
        where.append(f"({core._n('p.part_number')} LIKE ? OR {core._n('p.name')} LIKE ?)")
        args += [like, like]
    if a.get("only") == "uncounted":
        where.append("p.tracked=0")
    page = min(max(1, inum(a.get("page"), 1)), 100000)
    w = " WHERE " + " AND ".join(where)
    total = c.execute("SELECT COUNT(*) FROM parts p" + w, args).fetchone()[0]
    ids = [r[0] for r in c.execute("SELECT p.id FROM parts p" + w + f" ORDER BY p.shelf, p.name, p.part_number, p.brand LIMIT 60 OFFSET {(page - 1) * 60}", args)]
    rows = [core.decorate(r, st) for r in c.execute(core.PARTS_SQL + f" WHERE p.id IN ({','.join('?' * len(ids))}) ORDER BY p.shelf, p.name, p.part_number, p.brand", ids)] if ids else []
    keep = {k: a.get(k) for k in ("category", "shelf", "q", "only") if a.get(k)}
    return render_template("stocktake.html", nav="stock", rows=rows, total=total, page=page, pages=max(1, -(-total // 60)), f=a, keep=keep,
                           categories=[r[0] for r in q("SELECT DISTINCT category FROM parts WHERE active=1 AND category<>'' ORDER BY 1")],
                           shelves=[r[0] for r in q("SELECT DISTINCT shelf FROM parts WHERE active=1 AND shelf<>'' ORDER BY 1")])


@app.post("/orders/<int:oid>/update")
def order_update(oid):
    o, _ = load_order(oid)
    act = request.form.get("action")
    if o["status"] not in core.OPEN_STATUSES:
        flash("That order is already closed.", "warn")
    elif act == "date":
        d = parse_date(request.form.get("expected_date"))
        if d:
            db().execute("UPDATE orders SET expected_date=? WHERE id=?", (d.isoformat(), oid))
            audit("Order date changed", f"#{oid}: expected {d.isoformat()}")
            flash("Expected date changed.", "good")
    elif act == "close":
        got = q1("SELECT COALESCE(SUM(qty_received),0) FROM order_lines WHERE order_id=?", (oid,))[0]
        db().execute("UPDATE orders SET status=? WHERE id=?", ("Received" if got else "Cancelled", oid))
        audit("Order closed", f"#{oid} " + ("closed with items outstanding" if got else "cancelled"))
        flash("Order closed. Nothing more is expected on it.", "good")
    db().commit()
    return redirect(url_for("order_view", oid=oid))


# ------------------------------------------------------------------ owner pages
@app.route("/expenses", methods=["GET", "POST"])
@needs("expenses")
def expenses():
    boss = is_owner()
    if request.method == "POST":
        f = request.form
        if f.get("delete"):
            e = q1("SELECT * FROM expenses WHERE id=?", (inum(f.get("delete"), 0),))
            if e and not boss and (e["user_id"] != current_user()["id"] or e["date"] != TODAY().isoformat()):
                flash("You can delete only an expense you typed in today. Ask the owner about older ones.", "warn")
            elif e:
                db().execute("DELETE FROM expenses WHERE id=?", (e["id"],))
                audit("Expense deleted", f"{e['date']} {e['category']} R {e['amount']:,.2f}")
        else:
            d, amt = parse_date(f.get("date"), TODAY()), fnum(f.get("amount"))
            if amt <= 0 or amt > 100_000_000 or f.get("category") not in core.EXPENSE_CATS:
                flash("Choose a category and type an amount above zero.", "bad")
            else:
                ev = core.sale_vat(settings()) if f.get("has_vat") == "1" else 0.0
                db().execute("INSERT INTO expenses(date,category,description,amount,paid_by,ref,user_id,vat) VALUES(?,?,?,?,?,?,?,?)",
                             (d.isoformat(), f.get("category"), f.get("description", "").strip()[:200], round(amt, 2), f.get("paid_by", "")[:20], f.get("ref", "").strip()[:60], current_user()["id"], ev))
                audit("Expense added", f"{f.get('category')} R {amt:,.2f}")
                flash("Expense saved.", "good")
        db().commit()
        return redirect(url_for("expenses", month=request.args.get("month", "")))
    ms = parse_date((request.args.get("month") or "") + "-01", reports.month_start(TODAY()))
    me = reports.add_months(ms, 1)
    rows = q("SELECT * FROM expenses WHERE date>=? AND date<? AND (?=1 OR user_id=?) ORDER BY date DESC, id DESC",
             (ms.isoformat(), me.isoformat(), int(boss), current_user()["id"]))
    return render_template("expenses.html", nav="expenses", rows=rows, month=ms.strftime("%Y-%m"), cats=core.EXPENSE_CATS, boss=boss,
                           by_cat=reports.expenses_by_cat(db(), ms.isoformat(), me.isoformat()) if boss else [], total=sum(r["amount"] for r in rows))


@app.route("/dashboard")
@owner_only
def dashboard():
    c, st, t = db(), settings(), TODAY()
    ms = parse_date((request.args.get("month") or "") + "-01", reports.month_start(t))
    me = reports.add_months(ms, 1)
    s0, s1 = ms.isoformat(), me.isoformat()
    k = reports.kpis(c, s0, s1)
    frac = 1.0
    if ms == reports.month_start(t):
        frac = t.day / (me - ms).days
    level, verdict = reports.health(k, st, frac)
    series = reports.month_series(c, t)
    return render_template("dashboard.html", nav="dashboard", k=k, level=level, verdict=verdict, frac=frac, month=ms.strftime("%Y-%m"),
                           month_name=ms.strftime("%B %Y"), series=series, peak=max([max(m["sales"], m["expenses"]) for m in series] + [1]),
                           top=reports.top_sellers(c, s0, s1), users=reports.by_user(c, s0, s1), pay=reports.by_payment(c, s0, s1),
                           ss=reports.stock_summary(c, st), below=reports.below_lines(c, s0, s1, 15), cats=reports.expenses_by_cat(c, s0, s1))


@app.route("/insights")
@owner_only
def insights():
    c, st, t = db(), settings(), TODAY()
    rising, falling = reports.trends(c, t)
    mparts, msearch = reports.missed(c, t)
    s0 = (t - dt.timedelta(days=90)).isoformat()
    return render_template("insights.html", nav="insights", heat=reports.heatmap(c, t), recs=reports.reorder_recs(c, st, t),
                           slow=reports.slow_movers(c, st, t), rising=rising, falling=falling, brands=reports.brand_pref(c, t),
                           season=reports.seasonality(c, t), mparts=mparts, msearch=msearch,
                           mix=reports.category_mix(c, s0, (t + dt.timedelta(days=1)).isoformat()),
                           n_sales=q1("SELECT COUNT(*) FROM sales WHERE voided=0")[0])


@app.route("/report", methods=["GET", "POST"])
@owner_only
def report():
    t = TODAY()
    ms = reports.month_start(t)
    if request.method == "POST":
        d0, d1 = parse_date(request.form.get("start")), parse_date(request.form.get("end"))
        kind, pw = request.form.get("kind"), request.form.get("password", "")
        if not d0 or not d1 or d1 < d0:
            flash("Choose a start date and an end date.", "bad")
        elif kind == "pdf" and len(pw) < 6:
            flash("The report password needs at least 6 characters.", "bad")
        else:
            s0, s1 = d0.isoformat(), (d1 + dt.timedelta(days=1)).isoformat()
            name = f"{settings()['shop_name'].replace(' ', '-')}-{d0.isoformat()}-to-{d1.isoformat()}"
            if kind == "pdf":
                data = reports.build_pdf(db(), s0, s1, pw, current_user()["name"])
                audit("Owner report downloaded", f"{d0.isoformat()} to {d1.isoformat()}")
                db().commit()
                return send_file(io.BytesIO(data), as_attachment=True, download_name=f"Owner-report-{name}.pdf", mimetype="application/pdf")
            data = reports.build_xlsx(db(), s0, s1)
            lock = request.form.get("lock") == "1" and settings().get("report_password")
            if lock:
                data = encrypt_xlsx(data, settings()["report_password"])
            audit("Accountant pack downloaded", f"{d0.isoformat()} to {d1.isoformat()}" + (" (locked)" if lock else ""))
            db().commit()
            return send_file(io.BytesIO(data), as_attachment=True, download_name=f"Accountant-pack-{name}{'-LOCKED' if lock else ''}.xlsx")
    last_s = reports.add_months(ms, -1)
    return render_template("report.html", nav="report", two_s=reports.add_months(ms, -2).isoformat(), year_s=reports.add_months(ms, -12).isoformat(), this_s=ms.isoformat(), this_e=t.isoformat(), last_s=last_s.isoformat(),
                           last_e=(ms - dt.timedelta(days=1)).isoformat())


@app.route("/activity")
@owner_only
def activity():
    what = request.args.get("what", "")
    where, a = "1=1", []
    if what:
        where, a = "a.action LIKE ?", [f"%{what}%"]
    rows = q(f"SELECT a.*, u.name who FROM audit a LEFT JOIN users u ON u.id=a.user_id WHERE {where} ORDER BY a.id DESC LIMIT 400", a)
    return render_template("activity.html", nav="activity", rows=rows, what=what,
                           kinds=[r[0] for r in q("SELECT DISTINCT action FROM audit ORDER BY 1")])


@app.route("/settings", methods=["GET", "POST"])
@owner_only
def settings_page():
    c = db()
    if request.method == "POST":
        f, act = request.form, request.form.get("action")
        if act == "targets":
            vals = {"shop_name": f.get("shop_name", "").strip() or "Parts Mall Potchefstroom",
                    "target_margin": str(min(max(fnum(f.get("target_margin")) / 100, 0), 0.95)),
                    "max_discount": str(min(max(fnum(f.get("max_discount")) / 100, 0), 1)),
                    "sales_target": str(max(fnum(f.get("sales_target")), 0)), "profit_target": str(max(fnum(f.get("profit_target")), 0)),
                    "cover_weeks": str(min(max(fnum(f.get("cover_weeks"), 4), 1), 26)),
                    "below_target_policy": "password" if f.get("below_target_policy") == "password" else "reason",
                    "theme": f.get("theme") if f.get("theme") in ("a", "b", "c", "d") else settings().get("theme", "d"),
                    "motion": "0" if f.get("motion") == "0" else "1",
                    "vat_registered": "1" if f.get("vat_registered", "1") == "1" else "0",
                    "vat_rate": str(min(max(fnum(f.get("vat_rate"), 15) / 100, 0), 0.5)),
                    "cost_incl_vat": "1" if f.get("cost_incl_vat") == "1" else "0",
                    "vat_number": f.get("vat_number", "").strip()[:30], "shop_address": f.get("shop_address", "").strip()[:160],
                    "shop_phone": f.get("shop_phone", "").strip()[:40],
                    "returns_need_owner": "0" if f.get("returns_need_owner") == "0" else "1",
                    "owner_idle_min": str(int(min(max(fnum(f.get("owner_idle_min"), 20), 0), 600))),
                    "idle_min": str(int(min(max(fnum(f.get("idle_min"), 5), 0), 600))),
                    "return_days": str(int(min(max(fnum(f.get("return_days"), 30), 0), 3650)))}
            rp = f.get("report_password", "")
            if rp == "-":
                vals["report_password"] = ""
                audit("Report password removed")
            elif rp:
                if len(rp) < 6:
                    flash("The report password needs at least 6 characters. It was not changed.", "bad")
                else:
                    vals["report_password"] = rp[:60]
                    audit("Report password set")
            flag = os.path.join(core.DATA, "allow-other-devices.txt")     # read by the start-up program: takes effect at the next start
            if f.get("allow_lan") == "1" and not os.path.exists(flag):
                with open(flag, "w") as fh:
                    fh.write("Other devices on the shop network may open the app. Delete this file to switch that off.\n")
                audit("Other devices allowed", "Takes effect the next time the app is started")
            elif f.get("allow_lan") == "0" and os.path.exists(flag):
                os.remove(flag)
                audit("Other devices blocked", "Takes effect the next time the app is started")
            for k, v in vals.items():
                c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
            audit("Settings changed", f"margin {fnum(vals['target_margin']):.0%}, max discount {fnum(vals['max_discount']):.0%}, "
                  f"sales target {fnum(vals['sales_target']):,.0f}, profit target {fnum(vals['profit_target']):,.0f}")
            flash("Settings saved.", "good")
        elif act == "user_add":
            name, un, pw = f.get("name", "").strip(), f.get("username", "").strip().lower(), f.get("password", "")
            role = f.get("role") if f.get("role") in ("owner", "manager") else "assistant"
            pin = f.get("pin", "").strip()
            if not name or not un or len(pw) < (8 if role == "owner" else 6):
                flash("A new user needs a name, a username and a password of at least 6 characters (8 for an owner).", "bad")
            elif q1("SELECT 1 FROM users WHERE username=?", (un,)):
                flash("That username is already taken.", "bad")
            elif pin and role != "owner" and pin_problem(pin):
                flash(pin_problem(pin), "bad")
            else:
                c.execute("INSERT INTO users(name,username,pw_hash,role,pin_hash) VALUES(?,?,?,?,?)",
                          (name, un, generate_password_hash(pw), role, generate_password_hash(pin) if pin and role != "owner" else None))
                audit("User added", f"{name} ({role})")
                flash(f"{name} can now log in.", "good")
        elif act in ("user_pin", "user_role"):
            u = q1("SELECT * FROM users WHERE id=?", (inum(f.get("uid"), 0),))
            if u and act == "user_pin":
                pin = f.get("pin", "").strip()
                if u["role"] == "owner":
                    flash("The owner signs in with the full password, not a PIN.", "warn")
                elif pin == "":
                    c.execute("UPDATE users SET pin_hash=NULL WHERE id=?", (u["id"],))
                    audit("PIN removed", u["name"])
                    flash(f"{u['name']} now signs in with the password only.", "good")
                elif pin_problem(pin):
                    flash(pin_problem(pin), "bad")
                else:
                    c.execute("UPDATE users SET pin_fails=0, pin_hash=? WHERE id=?", (generate_password_hash(pin), u["id"]))
                    audit("PIN set", u["name"])
                    flash(f"PIN set for {u['name']}.", "good")
            elif u and act == "user_role":
                role = f.get("role") if f.get("role") in ("owner", "manager", "assistant") else u["role"]
                owners = q1("SELECT COUNT(*) FROM users WHERE role='owner' AND active=1")[0]
                if u["role"] == "owner" and role != "owner" and (owners <= 1 or u["id"] == current_user()["id"]):
                    flash("You cannot remove your own owner role, or the last owner.", "bad")
                elif role != u["role"]:
                    c.execute("UPDATE users SET role=?, pin_hash=CASE WHEN ?='owner' THEN NULL ELSE pin_hash END WHERE id=?", (role, role, u["id"]))
                    audit("Role changed", f"{u['name']}: {u['role']} to {role}")
                    flash(f"{u['name']} is now {'an' if role[0] in 'ao' else 'a'} {role}.", "good")
        elif act in ("user_pw", "user_off", "user_on"):
            u = q1("SELECT * FROM users WHERE id=?", (inum(f.get("uid"), 0),))
            if u and act == "user_pw":
                if len(f.get("password", "")) < (8 if u["role"] == "owner" else 6):
                    flash("The password needs at least 6 characters (8 for an owner).", "bad")
                else:
                    c.execute("UPDATE users SET pw_hash=? WHERE id=?", (generate_password_hash(f.get("password")), u["id"]))
                    audit("Password reset", u["name"])
                    flash(f"New password set for {u['name']}.", "good")
            elif u and act == "user_off":
                owners = q1("SELECT COUNT(*) FROM users WHERE role='owner' AND active=1")[0]
                if u["id"] == current_user()["id"] or (u["role"] == "owner" and owners <= 1):
                    flash("You cannot switch off your own account or the last owner.", "bad")
                else:
                    c.execute("UPDATE users SET active=0 WHERE id=?", (u["id"],))
                    audit("User switched off", u["name"])
                    flash(f"{u['name']} can no longer log in.", "good")
            elif u and act == "user_on":
                c.execute("UPDATE users SET active=1 WHERE id=?", (u["id"],))
                audit("User switched on", u["name"])
        elif act == "clear_demo":
            if f.get("confirm", "").strip().upper() != "DELETE":
                flash("Type DELETE in the box to confirm.", "bad")
            else:
                core.backup_today("-before-delete")
                for t in ("return_lines", "returns", "sale_lines", "sales", "stock_moves", "order_lines", "orders", "fitment", "parts", "suppliers", "expenses", "todos", "misses", "audit"):
                    c.execute(f"DELETE FROM {t}")
                c.execute("DELETE FROM users WHERE username LIKE 'sample\\_%' ESCAPE '\\'")
                c.execute("UPDATE settings SET value='0' WHERE key='demo'")
                audit("Sample data deleted", "All parts, sales, orders and expenses cleared")
                flash("All sample data deleted. The app is now empty and ready for real use.", "good")
        c.commit()
        return redirect(url_for("settings_page"))
    backups = sorted(os.listdir(core.BACKUPS), reverse=True)[:5] if os.path.isdir(core.BACKUPS) else []
    elog = os.path.join(core.DATA, "error.log")
    log_ok, log_bad = core.audit_intact(db())
    check = dict(log_ok=log_ok, log_bad=log_bad, db_ok=core.integrity_ok(), last_backup=core.latest_backup(), size_mb=os.path.getsize(core.DBF) / 1e6,
                 errors=open(elog, encoding="utf-8", errors="replace").read().count("\n[") if os.path.exists(elog) else 0, version=core.APP_VERSION)
    return render_template("settings.html", nav="settings", check=check, lan_on=os.path.exists(os.path.join(core.DATA, "allow-other-devices.txt")), upd=update_state(), licensing=licence.enabled(), share_purpose=SHARE_PURPOSE, users=q("SELECT * FROM users ORDER BY active DESC, role DESC, name"), backups=backups,
                           counts=q1("SELECT (SELECT COUNT(*) FROM parts) parts, (SELECT COUNT(*) FROM sales) sales"))


@app.post("/updates/asked")
@owner_only
def update_asked():
    db().execute("INSERT INTO settings(key,value) VALUES('update_asked',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (TODAY().isoformat(),))
    audit("Update requested", f"Owner asked the developer for a system update (version {core.APP_VERSION})")
    db().commit()
    flash("Noted. The reminder will stay quiet for a month while the developer works on it.", "good")
    return redirect(url_for("settings_page") + "#updates")


@app.post("/licence")
@owner_only
def licence_activate():
    key = "".join(request.form.get("key", "").split())[:2000]
    d, problem = licence.read_key(key)
    if not d:
        flash(problem, "bad")
    else:
        db().execute("INSERT INTO settings(key,value) VALUES('licence_key',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key,))
        fresh = licence.new_key_entered(d)
        if fresh:       # a newer key from the developer also clears a wrong "latest date" left by a PC clock that jumped ahead
            db().execute("UPDATE settings SET value=? WHERE key='last_seen'", (fresh,))
            _last_backup_day[0] = None
        audit("Licence entered", f"{d.get('shop', '')}: valid until {d['expires']}")
        db().commit()
        flash(f"Licence accepted. It is valid until {dmy(d['expires'])}.", "good")
    return redirect(url_for("settings_page") + "#licence")


SHARE_PURPOSE = "to find patterns in what sells and to improve how the shop is run"


@app.post("/share")
@owner_only
def share_toggle():
    on = request.form.get("share") == "1" and request.form.get("agree") == "1"
    c = db()
    vals = {"share_data": "1" if on else "0", "share_since": TODAY().isoformat() if on else "", "share_by": current_user()["name"] if on else ""}
    for k, v in vals.items():
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    audit("Data sharing switched " + ("on" if on else "off"), f"Sales data shared with the developer {SHARE_PURPOSE}" if on else "")
    c.commit()
    flash("Data sharing is on. Create a data file whenever you are ready to send one." if on else
          ("Data sharing is off. No data files can be created." if request.form.get("share") != "1" else "Tick the box to agree before switching it on."),
          "good" if on or request.form.get("share") != "1" else "bad")
    return redirect(url_for("settings_page") + "#share")


@app.post("/share/download")
@owner_only
def share_download():
    """A zip of CSV files for the developer. Only made when the owner has switched sharing on, and only when they press the button."""
    import csv, zipfile, json
    if settings().get("share_data") != "1":
        flash("Switch on data sharing first.", "warn")
        return redirect(url_for("settings_page") + "#share")
    c = db()
    staff = {r["id"]: i for i, r in enumerate(c.execute("SELECT id FROM users ORDER BY id"), 1)}
    sets = {
        "parts.csv": ("SELECT id part_id, part_number, name, brand, factory_number, interchange_group, category, supplier_id, cost, price, reorder_level, tracked, active FROM parts", None),
        "fitment.csv": ("SELECT part_number, make, model, engine FROM fitment", None),
        "sales.csv": ("SELECT id sale_id, ts, user_id staff_no, payment, voided FROM sales", "staff_no"),
        "sale_lines.csv": ("SELECT sale_id, part_id, qty, price, full_price, cost, vat, flag FROM sale_lines", None),
        "returns.csv": ("SELECT id return_id, ts, sale_id, user_id staff_no, refund_method FROM returns", "staff_no"),
        "return_lines.csv": ("SELECT return_id, part_id, qty, price, cost, vat, restock FROM return_lines", None),
        "stock_moves.csv": ("SELECT ts, part_id, qty, kind FROM stock_moves", None),
        "suppliers.csv": ("SELECT id supplier_id, name, lead_days FROM suppliers", None),
        "orders.csv": ("SELECT id order_id, supplier_id, order_date, expected_date, received_date, status FROM orders", None),
        "order_lines.csv": ("SELECT order_id, part_id, qty, qty_received, unit_cost FROM order_lines", None),
        "expenses.csv": ("SELECT date, category, amount FROM expenses", None),
        "missed_sales.csv": ("SELECT ts, part_id, query FROM misses", None),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, (sql, staff_col) in sets.items():
            cur = c.execute(sql)
            cols = [d[0] for d in cur.description]
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(cols)
            for r in cur:
                row = list(r)
                if staff_col:
                    row[cols.index(staff_col)] = staff.get(row[cols.index(staff_col)], 0)
                w.writerow([core.safe_cell(v) for v in row])
            z.writestr(name, buf.getvalue())
        z.writestr("about.json", json.dumps({"shop": settings()["shop_name"], "created": NOW(), "app_version": core.APP_VERSION,
                   "purpose": SHARE_PURPOSE, "agreed_by": settings().get("share_by", ""), "agreed_on": settings().get("share_since", ""),
                   "left_out": "customer names, staff names (numbers only), supplier contact details, notes and reasons, passwords, activity log"}, indent=1))
    c.execute("INSERT INTO settings(key,value) VALUES('share_last',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (TODAY().isoformat(),))
    audit("Data file created for the developer")
    c.commit()
    out.seek(0)
    return send_file(out, as_attachment=True, download_name=f"shop-data-{TODAY().isoformat()}.zip")


@app.route("/backup.db")
@owner_only
def backup_download():
    core.backup_today()
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        os.remove(path)
        core.copy_db(path)
        with open(path, "rb") as fh:
            data = io.BytesIO(fh.read())
    finally:
        if os.path.exists(path):
            os.remove(path)
    audit("Backup downloaded")
    db().commit()
    return send_file(data, as_attachment=True, download_name=f"shop-backup-{TODAY().isoformat()}.db")


# ------------------------------------------------------------------ report a problem to the developer
def error_log_tail(ref="", lines=160):
    """The end of the error log, or just the entry with this reference when it is there."""
    f = os.path.join(core.DATA, "error.log")
    if not os.path.exists(f):
        return ""
    text = open(f, encoding="utf-8", errors="replace").read()[-400_000:]
    if ref and f"REF {ref} " in text:
        part = text[text.rindex("\n[", 0, text.index(f"REF {ref} ")):]
        nxt = part.find("\n[", 5)
        return part[:nxt if nxt > 0 else None].strip()
    return "\n".join(text.splitlines()[-lines:])


def picture_kind(data):
    return "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "jpg" if data[:3] == b"\xff\xd8\xff" else None


@app.route("/problem", methods=["GET", "POST"])
def problem():
    """Anyone can write down a problem (with a picture of the screen). It is kept here until someone sends it on."""
    u = current_user()
    if request.method == "POST":
        f = request.form
        what = f.get("what", "").replace("\x00", "").strip()[:2000]
        if len(what) < 5:
            flash("Describe what went wrong in a few words.", "bad")
            return redirect(url_for("problem"))
        shot, up = "", request.files.get("shot")
        data = up.read(5 * 1024 * 1024 + 1) if up and up.filename else b""
        if data and (len(data) > 5 * 1024 * 1024 or not picture_kind(data)):
            flash("The picture must be a PNG or JPG of at most 5 MB. The report was saved without it.", "warn")
            data = b""
        pid = db().execute("INSERT INTO problems(ts,user_id,page,what,doing,version,browser,err_ref) VALUES(?,?,?,?,?,?,?,?)",
                           (NOW(), u["id"], f.get("page", "")[:200], what, f.get("doing", "").replace("\x00", "").strip()[:2000], core.APP_VERSION,
                            (request.headers.get("User-Agent") or "")[:200], "".join(ch for ch in f.get("ref", "") if ch.isalnum())[:12])).lastrowid
        if data:
            folder = os.path.join(core.DATA, "problems")
            os.makedirs(folder, exist_ok=True)
            shot = f"P{pid:05d}.{picture_kind(data)}"
            with open(os.path.join(folder, shot), "wb") as fh:
                fh.write(data)
            db().execute("UPDATE problems SET shot=? WHERE id=?", (shot, pid))
        audit("Problem reported", f"P{pid:05d}: {what[:80]}")
        db().commit()
        return redirect(url_for("problem", done=pid))
    done = q1("SELECT * FROM problems WHERE id=? AND (user_id=? OR ?=1)", (inum(request.args.get("done"), 0), u["id"], int(is_owner())))
    rows = q("SELECT p.*, u.name who FROM problems p LEFT JOIN users u ON u.id=p.user_id WHERE (p.user_id=? OR ?=1) ORDER BY p.id DESC LIMIT 100",
             (u["id"], int(is_owner())))
    page = same_site(request.referrer) or ""
    return render_template("problem.html", nav="problem", rows=rows, done=done, page=request.args.get("page", page)[:200],
                           ref="".join(ch for ch in request.args.get("ref", "") if ch.isalnum())[:12])


def load_problem(pid):
    u = current_user()
    p = q1("SELECT p.*, u.name who, u.role FROM problems p LEFT JOIN users u ON u.id=p.user_id WHERE p.id=? AND (p.user_id=? OR ?=1)",
           (pid, u["id"], int(is_owner())))
    if not p:
        abort(404)
    return p


@app.route("/problem/<int:pid>/file.zip")
def problem_file(pid):
    """One file to attach to an email or WhatsApp: the description, the picture, and the technical details. No shop data."""
    import zipfile, platform
    p = load_problem(pid)
    st = settings()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.txt", f"PROBLEM REPORT P{pid:05d}\n{st['shop_name']}\n\nWhen: {p['ts']}\nReported by: {p['who'] or '?'} ({p['role'] or '?'})\n"
                   f"Page they were on: {p['page'] or 'not recorded'}\nError reference: {p['err_ref'] or 'none'}\n\nWHAT WENT WRONG\n{p['what']}\n\n"
                   f"WHAT THEY WERE DOING\n{p['doing'] or '(not filled in)'}\n")
        counts = q1("SELECT (SELECT COUNT(*) FROM parts) parts, (SELECT COUNT(*) FROM sales) sales, (SELECT COUNT(*) FROM users WHERE active=1) users")
        z.writestr("technical.txt", f"App version now: {core.APP_VERSION}\nApp version when reported: {p['version']}\nPackaged program: {core.FROZEN}\n"
                   f"System: {platform.platform()}\nPython: {platform.python_version()}\nBrowser: {p['browser']}\nLicence: {lic()['mode']}\n"
                   f"Size: {counts['parts']} parts, {counts['sales']} sales, {counts['users']} people\nData file healthy: {core.integrity_ok()}\n"
                   f"Other devices allowed: {os.path.exists(os.path.join(core.DATA, 'allow-other-devices.txt'))}\n")
        z.writestr("error-log.txt", error_log_tail(p["err_ref"]) or "No errors have been logged.")
        shot = os.path.join(core.DATA, "problems", os.path.basename(p["shot"])) if p["shot"] else ""
        if shot and os.path.exists(shot):
            z.write(shot, "screen-picture" + os.path.splitext(shot)[1])
    out.seek(0)
    return send_file(out, as_attachment=True, download_name=f"Problem-P{pid:05d}-{st['shop_name'].replace(' ', '-')}.zip", mimetype="application/zip")


@app.route("/problem/<int:pid>/picture")
def problem_picture(pid):
    p = load_problem(pid)
    f = os.path.join(core.DATA, "problems", os.path.basename(p["shot"] or "x"))
    if not p["shot"] or not os.path.exists(f):
        abort(404)
    return send_file(f, mimetype="image/png" if f.endswith(".png") else "image/jpeg")


@app.post("/problem/<int:pid>/sent")
def problem_sent(pid):
    p = load_problem(pid)
    new = request.form.get("status") if request.form.get("status") in ("New", "Sent", "Fixed") else "Sent"
    if new == "Fixed" and not is_owner():
        new = "Sent"
    db().execute("UPDATE problems SET status=? WHERE id=?", (new, p["id"]))
    db().commit()
    return redirect(url_for("problem"))


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def oops(e):
    msg = {404: "That page does not exist.", 405: "That page cannot be opened this way. Use the buttons in the app.",
           413: "That file is too big (the limit is 8 MB)."}.get(e.code, getattr(e, "description", ""))
    if request.path.startswith("/api/"):
        return jsonify(error=msg), e.code
    return render_template("error.html", code=e.code, msg=msg), e.code


@app.errorhandler(Exception)
def crashed(e):
    """Anything unexpected: keep the app running, save the details for the developer, tell the person their data is safe."""
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return render_template("error.html", code=e.code, msg=e.description), e.code
    c = g.pop("db", None)
    if c is not None:
        c.rollback()
        c.close()
    ref = ""
    try:
        with open(os.path.join(core.DATA, "error.log"), "a", encoding="utf-8") as fh:
            ref = secrets.token_hex(3).upper()
            fh.write(f"\n[{NOW()}] REF {ref} {request.method} {request.path}\n{traceback.format_exc()}")
    except OSError:
        pass
    busy = isinstance(e, sqlite3.OperationalError) and "locked" in str(e)
    msg = ("The app was busy saving something else. Wait a moment and try again." if busy else
           "Something unexpected happened. Nothing was half-saved and your data is safe. Go back and try again. "
           "If it keeps happening, use 'Report a problem' at the bottom of the page so the developer can fix it.")
    if request.path.startswith("/api/"):
        return jsonify(error=msg + (f" (reference {ref})" if ref and not busy else ""), ref=ref), 500
    try:
        return render_template("error.html", code=500, msg=msg, ref="" if busy else ref), 500
    except Exception:
        return msg, 500
