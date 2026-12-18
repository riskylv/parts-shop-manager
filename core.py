"""Database, shared queries and pricing rules for the shop app.

Designed and built by Elvin Varghese (elvinvarghese15@gmail.com), 2026.
"""
import os, sys, math, hmac, hashlib, sqlite3, datetime as dt

APP_VERSION = "2.2"
APP_AUTHOR = "Elvin Varghese"
APP_CONTACT = "elvinvarghese15@gmail.com"
UPDATE_EVERY_DAYS = 182    # remind the owner to ask for a system update twice a year
UPDATE_SNOOZE_DAYS = 30    # after they say they have asked, stay quiet this long

FROZEN = bool(getattr(sys, "frozen", False))                      # True in the packaged program (no readable source)
BASE = os.path.dirname(os.path.abspath(__file__))
RES = getattr(sys, "_MEIPASS", BASE)                              # where the screens and styles live
APP_DIR = os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else BASE
DATA = os.path.join(APP_DIR, "data")                              # the shop's data always sits next to the program
DBF = os.path.join(DATA, "shop.db")
BACKUPS = os.path.join(DATA, "backups")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT UNIQUE NOT NULL,
  pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'assistant', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS suppliers(id INTEGER PRIMARY KEY, name TEXT NOT NULL, contact TEXT, phone TEXT, email TEXT,
  lead_days INTEGER DEFAULT 2, notes TEXT, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS parts(id INTEGER PRIMARY KEY, part_number TEXT NOT NULL, name TEXT NOT NULL, brand TEXT NOT NULL DEFAULT '',
  factory_number TEXT DEFAULT '', interchange_group TEXT DEFAULT '', category TEXT DEFAULT '', supplier_id INTEGER,
  cost REAL NOT NULL DEFAULT 0, price REAL NOT NULL DEFAULT 0, reorder_level INTEGER NOT NULL DEFAULT 2, shelf TEXT DEFAULT '',
  tracked INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, UNIQUE(part_number, brand));
CREATE TABLE IF NOT EXISTS fitment(id INTEGER PRIMARY KEY, part_number TEXT NOT NULL, make TEXT NOT NULL, model TEXT NOT NULL, engine TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, supplier_id INTEGER NOT NULL, order_date TEXT NOT NULL, expected_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Ordered', received_date TEXT, invoice_no TEXT DEFAULT '', notes TEXT DEFAULT '', created_by INTEGER);
CREATE TABLE IF NOT EXISTS order_lines(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, part_id INTEGER NOT NULL, qty INTEGER NOT NULL,
  unit_cost REAL NOT NULL DEFAULT 0, qty_received INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sales(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, user_id INTEGER NOT NULL, payment TEXT NOT NULL DEFAULT 'Cash',
  customer TEXT DEFAULT '', reason TEXT DEFAULT '', approved_by INTEGER, token TEXT, voided INTEGER NOT NULL DEFAULT 0, void_reason TEXT, voided_by INTEGER, voided_at TEXT);
CREATE TABLE IF NOT EXISTS sale_lines(id INTEGER PRIMARY KEY, sale_id INTEGER NOT NULL, part_id INTEGER NOT NULL, qty INTEGER NOT NULL,
  price REAL NOT NULL, full_price REAL NOT NULL, cost REAL NOT NULL, flag TEXT NOT NULL DEFAULT 'OK', vat REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS returns(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, sale_id INTEGER NOT NULL, user_id INTEGER NOT NULL, approved_by INTEGER,
  refund_method TEXT NOT NULL DEFAULT 'Cash', reason TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS return_lines(id INTEGER PRIMARY KEY, return_id INTEGER NOT NULL, sale_line_id INTEGER NOT NULL, part_id INTEGER NOT NULL,
  qty INTEGER NOT NULL, price REAL NOT NULL, cost REAL NOT NULL, vat REAL NOT NULL DEFAULT 0, restock INTEGER NOT NULL DEFAULT 1, faulty_status TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS stock_moves(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, part_id INTEGER NOT NULL, qty INTEGER NOT NULL, kind TEXT NOT NULL,
  ref TEXT DEFAULT '', user_id INTEGER);
CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, date TEXT NOT NULL, category TEXT NOT NULL, description TEXT DEFAULT '', amount REAL NOT NULL,
  paid_by TEXT DEFAULT '', ref TEXT DEFAULT '', user_id INTEGER);
CREATE TABLE IF NOT EXISTS todos(id INTEGER PRIMARY KEY, text TEXT NOT NULL, due TEXT, created_by INTEGER, created_at TEXT, done INTEGER NOT NULL DEFAULT 0,
  done_by INTEGER, done_at TEXT);
CREATE TABLE IF NOT EXISTS problems(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, user_id INTEGER, page TEXT DEFAULT '', what TEXT NOT NULL, doing TEXT DEFAULT '',
  shot TEXT DEFAULT '', version TEXT DEFAULT '', browser TEXT DEFAULT '', err_ref TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'New');
CREATE TABLE IF NOT EXISTS misses(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, part_id INTEGER, query TEXT DEFAULT '', user_id INTEGER);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, user_id INTEGER, action TEXT NOT NULL, detail TEXT DEFAULT '', h TEXT);
CREATE INDEX IF NOT EXISTS ix_moves_part ON stock_moves(part_id);
CREATE INDEX IF NOT EXISTS ix_sl_sale ON sale_lines(sale_id);
CREATE INDEX IF NOT EXISTS ix_sl_part ON sale_lines(part_id);
CREATE INDEX IF NOT EXISTS ix_sales_ts ON sales(ts);
CREATE INDEX IF NOT EXISTS ix_fit_pn ON fitment(part_number);
CREATE INDEX IF NOT EXISTS ix_fit_mm ON fitment(make, model);
CREATE INDEX IF NOT EXISTS ix_ol_part ON order_lines(part_id);
CREATE INDEX IF NOT EXISTS ix_ol_order ON order_lines(order_id);
CREATE INDEX IF NOT EXISTS ix_orders_status ON orders(status, expected_date);
CREATE INDEX IF NOT EXISTS ix_parts_pn ON parts(part_number);
CREATE INDEX IF NOT EXISTS ix_exp_date ON expenses(date);
CREATE INDEX IF NOT EXISTS ix_moves_ref ON stock_moves(ref);
CREATE INDEX IF NOT EXISTS ix_moves_pq ON stock_moves(part_id, qty);
CREATE INDEX IF NOT EXISTS ix_misses_ts ON misses(ts);
CREATE INDEX IF NOT EXISTS ix_ret_ts ON returns(ts);
CREATE INDEX IF NOT EXISTS ix_ret_sale ON returns(sale_id);
CREATE INDEX IF NOT EXISTS ix_retl_ret ON return_lines(return_id);
CREATE INDEX IF NOT EXISTS ix_retl_line ON return_lines(sale_line_id);
"""

DEFAULTS = {"shop_name": "Parts Mall Potchefstroom", "theme": "d", "motion": "1", "target_margin": "0.25", "max_discount": "0.10", "sales_target": "150000",
            "profit_target": "25000", "cover_weeks": "4", "below_target_policy": "reason", "demo": "0",
            "vat_registered": "1", "vat_rate": "0.15", "cost_incl_vat": "0", "vat_number": "", "shop_address": "", "shop_phone": "",
            "returns_need_owner": "1", "owner_idle_min": "20", "idle_min": "5", "return_days": "30", "report_password": "", "licence_key": "", "last_seen": "", "share_data": "0", "share_since": "", "share_by": "", "share_last": ""}
EXPENSE_CATS = ["Rent", "Wages", "Electricity & water", "Telephone & internet", "Transport & fuel", "Bank charges",
                "Marketing", "Repairs & maintenance", "Stationery & packaging", "Insurance", "Accounting fees", "Other"]
PAYMENTS = ["Cash", "Card", "EFT", "Account"]
OPEN_STATUSES = ("Ordered", "Part received")


def connect():
    os.makedirs(DATA, exist_ok=True)
    c = sqlite3.connect(DBF, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=20000")
    return c


def init_db():
    c = connect()
    c.execute("PRAGMA journal_mode=WAL")   # survives a power cut mid-write and lets several people work at once
    c.execute("PRAGMA synchronous=FULL")
    c.executescript(SCHEMA)
    if "vat" not in [r[1] for r in c.execute("PRAGMA table_info(sale_lines)")]:     # databases made before version 1.5
        c.execute("ALTER TABLE sale_lines ADD COLUMN vat REAL NOT NULL DEFAULT 0")
    for table, col, ddl in (("audit", "h", "TEXT"), ("parts", "added_by", "INTEGER"), ("parts", "reviewed", "INTEGER NOT NULL DEFAULT 1"),
                            ("expenses", "vat", "REAL NOT NULL DEFAULT 0"),            # added in version 1.6
                            ("users", "pin_hash", "TEXT"), ("users", "pin_fails", "INTEGER NOT NULL DEFAULT 0"), ("parts", "alt_numbers", "TEXT NOT NULL DEFAULT ''"),
                            ("suppliers", "vat_number", "TEXT DEFAULT ''"), ("suppliers", "address", "TEXT DEFAULT ''"),
                            ("suppliers", "account_no", "TEXT DEFAULT ''"), ("suppliers", "terms", "TEXT DEFAULT ''"),
                            ("order_lines", "qty_returned", "INTEGER NOT NULL DEFAULT 0")):   # added in version 1.7
        if col not in [r[1] for r in c.execute(f"PRAGMA table_info({table})")]:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    cols = [r[1] for r in c.execute("PRAGMA table_info(sales)")]
    if "token" not in cols:                # databases made by version 1.0
        c.execute("ALTER TABLE sales ADD COLUMN token TEXT")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_sales_token ON sales(token) WHERE token IS NOT NULL")
    for k, v in DEFAULTS.items():
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
    today = dt.date.today().isoformat()
    c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('installed_on',?)", (today,))
    seen = c.execute("SELECT value FROM settings WHERE key='version_seen'").fetchone()
    if not seen or seen[0] != APP_VERSION:      # a new version was installed: that counts as the latest system update
        for k, v in (("version_seen", APP_VERSION), ("update_last", today), ("update_asked", "")):
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    c.commit()
    c.close()


def copy_db(dst):
    """Safe copy of the live database (works while people are using the app)."""
    src = sqlite3.connect(DBF, timeout=20)
    out = sqlite3.connect(dst)
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()


def backup_today(tag=""):
    """Keep one copy of the database per day, for the last 30 days. Never raises: a failed backup must not stop the shop."""
    try:
        if not os.path.exists(DBF):
            return None
        os.makedirs(BACKUPS, exist_ok=True)
        name = f"shop-{dt.date.today().isoformat()}{tag}.db"
        dst = os.path.join(BACKUPS, name)
        if tag or not os.path.exists(dst):
            tmp = dst + ".part"
            if os.path.exists(tmp):
                os.remove(tmp)
            copy_db(tmp)
            os.replace(tmp, dst)
        daily = sorted(f for f in os.listdir(BACKUPS) if f.startswith("shop-") and f.endswith(".db") and len(f) == len("shop-2026-01-01.db"))
        for f in daily[:-30]:
            os.remove(os.path.join(BACKUPS, f))
        return dst
    except Exception:
        return None


def integrity_ok():
    """True when SQLite reports the database file is sound."""
    try:
        c = sqlite3.connect(DBF, timeout=20)
        r = c.execute("PRAGMA quick_check").fetchone()[0]
        c.close()
        return r == "ok"
    except sqlite3.Error:
        return False


def latest_backup():
    if not os.path.isdir(BACKUPS):
        return None
    files = sorted(f for f in os.listdir(BACKUPS) if f.endswith(".db"))
    return files[-1] if files else None


def get_settings(c):
    s = dict(DEFAULTS)
    s.update({r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings")})
    return s


def fnum(v, default=0.0):
    """Text to number that never fails: blanks, words, 'nan' and 'inf' all give the default."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) and abs(x) < 1e12 else default


def inum(v, default=0):
    """Text to whole number that never fails."""
    x = fnum(v, None)
    if x is None:
        return default
    return int(x)


def vat_info(st):
    """(registered, rate, costs_entered_including_vat). Selling prices are always what the customer pays, VAT included."""
    rate = min(max(fnum(st.get("vat_rate"), 0.15), 0.0), 0.5)
    return st.get("vat_registered", "1") == "1", rate, st.get("cost_incl_vat", "0") == "1"


def sale_vat(st):
    """The VAT rate inside a selling price: the rate when the shop is registered for VAT, otherwise none."""
    reg, rate, _ = vat_info(st)
    return rate if reg else 0.0


def net_cost(cost, st):
    """What a part really costs the shop. A VAT-registered shop claims the VAT on purchases back, so its cost is
    the price before VAT. A shop that is not registered cannot claim it, so the VAT is part of its cost."""
    reg, rate, incl = vat_info(st)
    if reg:
        return cost / (1 + rate) if incl else cost
    return cost if incl else cost * (1 + rate)


def cost_floor(cost, st):
    """The lowest customer price (VAT included) that still covers what the part cost."""
    return round(net_cost(cost, st) * (1 + sale_vat(st)), 2)


def lowest_price(cost, price, st):
    """Lowest price staff may charge without the owner: keeps the target margin (worked out before VAT)
    and stays within the biggest discount. Like the selling price, it includes VAT."""
    if price <= 0:
        return 0.0
    margin, max_disc = fnum(st["target_margin"]), fnum(st["max_discount"])
    by_margin = net_cost(cost, st) / (1 - margin) * (1 + sale_vat(st)) if margin < 1 else price
    by_discount = price * (1 - max_disc)
    return round(min(price, max(by_margin, by_discount)), 2)


def price_flag(charged, floor, lowest):
    if charged < floor - 0.005:
        return "BELOW COST"
    if charged < lowest - 0.005:
        return "BELOW TARGET"
    return "OK"


# Stock and on-order are worked out per part through indexes, so one part or one page of parts is quick
# however many years of sales the shop has.
PARTS_SQL = """
SELECT p.*,
  COALESCE((SELECT SUM(m.qty) FROM stock_moves m WHERE m.part_id=p.id),0) AS stock,
  COALESCE((SELECT SUM(l.qty-l.qty_received) FROM order_lines l JOIN orders od ON od.id=l.order_id
            WHERE l.part_id=p.id AND od.status IN ('Ordered','Part received')),0) AS on_order,
  (SELECT sp.name FROM suppliers sp WHERE sp.id=p.supplier_id) AS supplier
FROM parts p
"""


# Same columns as PARTS_SQL, built for reading the whole shop at once (one pass over the stock history).
PARTS_BULK = """
SELECT p.*, COALESCE(s.stock,0) AS stock, COALESCE(o.on_order,0) AS on_order, sup.name AS supplier
FROM parts p
LEFT JOIN (SELECT part_id, SUM(qty) AS stock FROM stock_moves GROUP BY part_id) s ON s.part_id=p.id
LEFT JOIN (SELECT l.part_id, SUM(l.qty-l.qty_received) AS on_order FROM order_lines l JOIN orders od ON od.id=l.order_id
           WHERE od.status IN ('Ordered','Part received') GROUP BY l.part_id) o ON o.part_id=p.id
LEFT JOIN suppliers sup ON sup.id=p.supplier_id
"""


def part_status(tracked, stock, reorder):
    if not tracked:
        return "Not counted"
    if stock < 0:
        return "Count needed"
    if stock == 0:
        return "Out of stock"
    if stock <= reorder:
        return "Low"
    return "OK"


def decorate(row, st):
    d = dict(row)
    d["lowest"] = lowest_price(d["cost"], d["price"], st)
    d["cost_net"] = round(net_cost(d["cost"], st), 4)
    d["cost_floor"] = cost_floor(d["cost"], st)
    d["vat"] = sale_vat(st)
    d["status"] = part_status(d["tracked"], d["stock"], d["reorder_level"])
    d["code"] = f'{d["part_number"]} {d["brand"]}'.strip()
    d["alts"] = alt_show(d.get("alt_numbers"))
    return d


def norm(text):
    return (text or "").upper().replace("-", "").replace(" ", "").strip()


def _n(col):
    return f"REPLACE(REPLACE(UPPER({col}),'-',''),' ','')"


def search_parts(c, st, q="", mode="all", make="", model="", engine="", brand="", category="", status="", page=1, per=15):
    where, a = ["p.active=1"], []
    qv = norm(q)
    if qv:
        like = f"%{qv}%"
        cols = {"number": ["p.part_number"], "factory": ["p.factory_number"], "name": ["p.name"]}.get(
            mode, ["p.part_number", "p.factory_number", "p.name"])
        alt = mode in ("all", "number") and len(qv) >= 4        # an alternative number typed on the part finds it too
        whole = " OR ".join(f"{_n(col)} LIKE ?" for col in cols) + (" OR p.alt_numbers LIKE ?" if alt else "")
        a += [like] * len(cols) + ([like] if alt else [])
        words = [norm(w) for w in str(q).replace(",", " ").split() if norm(w)][:6]
        if mode == "all" and len(words) > 1:
            # "g4fc oil": every word must be found somewhere: number, name, brand, or a vehicle or engine the part fits
            veh = _n("f.make||' '||f.model||' '||COALESCE(f.engine,'')")
            each = [f"({_n('p.part_number')} LIKE ? OR {_n('p.name')} LIKE ? OR {_n('p.brand')} LIKE ? OR {_n('p.factory_number')} LIKE ? OR {_n('p.category')} LIKE ?"
                    f" OR p.part_number IN (SELECT f.part_number FROM fitment f WHERE {veh} LIKE ?))" for _ in words]
            whole = f"({whole}) OR ({' AND '.join(each)})"
            for w in words:
                a += [f"%{w}%"] * 6
        elif mode == "all":
            veh = _n("f.make||' '||f.model||' '||COALESCE(f.engine,'')")
            whole += f" OR (LENGTH(?)>=3 AND p.part_number IN (SELECT f.part_number FROM fitment f WHERE {veh} LIKE ?))"     # just "g4fc" or "accent"
            a += [qv, like]
        where.append("(" + whole + ")")
    fit, fa = [], []
    for col, val in (("make", make), ("model", model), ("engine", engine)):
        if val:
            fit.append(f"f.{col}=?")
            fa.append(val)
    if fit:
        where.append("p.part_number IN (SELECT f.part_number FROM fitment f WHERE " + " AND ".join(fit) + ")")
        a += fa
    if brand:
        where.append("p.brand=?")
        a.append(brand)
    if category:
        where.append("p.category=?")
        a.append(category)
    if status == "uncounted":
        where.append("p.tracked=0")
    if status == "new":
        where.append("p.reviewed=0")
    if status == "margin":      # full selling price no longer makes the target margin
        reg, rate, incl = vat_info(st)
        v = rate if reg else 0.0
        k = (1 / (1 + rate) if incl else 1.0) if reg else (1.0 if incl else 1 + rate)
        where.append("p.price>0 AND p.cost>0 AND (p.price/? - p.cost*?) < ?*(p.price/?) - 0.005")
        a += [1 + v, k, fnum(st["target_margin"]), 1 + v]
    w = " WHERE " + " AND ".join(where)
    order = " ORDER BY p.part_number, p.price DESC, p.id"
    if status == "low":      # low, out of stock or below zero: needs the stock figure, so it is filtered after working that out
        inner = f"SELECT * FROM ({PARTS_BULK}{w}) WHERE tracked=1 AND stock<=reorder_level"
        total = c.execute(f"SELECT COUNT(*) FROM ({inner})", a).fetchone()[0]
        sql = inner + " ORDER BY part_number, price DESC, id"
        if per:
            sql += f" LIMIT {int(per)} OFFSET {max(0, (page - 1) * per)}"
        return [decorate(r, st) for r in c.execute(sql, a)], total
    total = c.execute("SELECT COUNT(*) FROM parts p" + w, a).fetchone()[0]
    lim = f" LIMIT {int(per)} OFFSET {max(0, (page - 1) * per)}" if per else ""
    ids = [r[0] for r in c.execute("SELECT p.id FROM parts p" + w + order + lim, a)]
    if not ids:
        return [], total
    got = {r["id"]: decorate(r, st) for r in c.execute(PARTS_SQL + f" WHERE p.id IN ({','.join('?' * len(ids))})", ids)} if len(ids) <= 900 else \
          {r["id"]: decorate(r, st) for r in c.execute(PARTS_SQL + w, a)}
    return [got[i] for i in ids if i in got], total


def get_part(c, st, pid):
    r = c.execute(PARTS_SQL + " WHERE p.id=?", (pid,)).fetchone()
    return decorate(r, st) if r else None


def alt_list(text):
    """'25100-03011, 2510003012' -> ['2510003011', '2510003012'] (tidied, no repeats)."""
    out = []
    for bit in str(text or "").replace(";", ",").replace("\n", ",").split(","):
        n = norm(bit)
        if len(n) >= 3 and n not in out:
            out.append(n)
    return out[:30]


def alt_store(text):
    """Stored as ',A,B,' so one number can be looked up exactly."""
    a = alt_list(text)
    return "," + ",".join(a) + "," if a else ""


def alt_show(stored):
    return ", ".join(x for x in str(stored or "").split(",") if x)


def compatible(c, st, part):
    """Parts that can be offered instead of this one: the same part number in another brand, any number captured as an
    alternative (in either direction), or parts given the same group code."""
    me = norm(part["part_number"])
    keys = [me] + [x for x in str(part.get("alt_numbers") or "").split(",") if x]
    marks = ",".join("?" * len(keys))
    sql = PARTS_SQL + f" WHERE p.active=1 AND p.id<>? AND ({_n('p.part_number')} IN ({marks}) OR p.alt_numbers LIKE ?"
    args = [part["id"]] + keys + [f"%,{me},%"]
    if part["interchange_group"]:
        sql += " OR p.interchange_group=?"
        args.append(part["interchange_group"])
    out = [decorate(r, st) for r in c.execute(sql + ")", args)]
    out.sort(key=lambda r: (-(1 if r["stock"] > 0 else 0), r["price"]))
    return out


_chain_key = [None]


def chain_key():
    """Secret used to seal the activity log. It lives in data/secret.key, next to the data."""
    if _chain_key[0] is None:
        f = os.path.join(DATA, "secret.key")
        _chain_key[0] = (open(f).read().strip() if os.path.exists(f) else "no-key").encode()
    return _chain_key[0]


def _seal(prev, ts, user_id, action, detail):
    return hmac.new(chain_key(), f"{prev}|{ts}|{user_id}|{action}|{detail}".encode("utf-8"), hashlib.sha256).hexdigest()


def log(c, user_id, action, detail=""):
    """Adds an entry to the activity log. Each entry is sealed together with the one before it, so an entry that is
    later edited or removed straight in the data file shows up in Settings > System check."""
    if not c.in_transaction:
        c.execute("BEGIN IMMEDIATE")
    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    last = c.execute("SELECT h FROM audit WHERE h IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    prev = last[0] if last else ""
    c.execute("INSERT INTO audit(ts,user_id,action,detail,h) VALUES(?,?,?,?,?)", (ts, user_id, action, detail, _seal(prev, ts, user_id, action, detail)))


def audit_intact(c):
    """(True, None) when every sealed entry still matches; otherwise (False, id of the first entry that does not)."""
    prev = ""
    for r in c.execute("SELECT id, ts, user_id, action, detail, h FROM audit WHERE h IS NOT NULL ORDER BY id"):
        if not hmac.compare_digest(r["h"], _seal(prev, r["ts"], r["user_id"], r["action"], r["detail"])):
            return False, r["id"]
        prev = r["h"]
    return True, None


def safe_cell(v):
    """Text that starts like a spreadsheet formula is made plain, so nothing typed into the app can run in Excel."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def move(c, part_id, qty, kind, ref, user_id, ts=None):
    c.execute("INSERT INTO stock_moves(ts,part_id,qty,kind,ref,user_id) VALUES(?,?,?,?,?,?)",
              (ts or dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), part_id, qty, kind, ref, user_id))
