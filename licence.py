"""Licence check for the shop app: offline keys signed by the developer.

Designed and built by Elvin Varghese (elvinvarghese15@gmail.com), 2026.

How it works: the developer holds a private signing key. The app only holds the matching public key
(licence_pub.py), which can check a licence but cannot create one. A licence names the shop, the
computer it is for, and the date it runs out. When it runs out the app becomes read-only: everything
can still be viewed and exported, nothing is deleted, but nothing new can be recorded.
"""
import base64, hashlib, hmac, json, os, platform, sys, time, uuid, datetime as dt

try:
    from licence_pub import PUBLIC_KEY_B64
except ImportError:          # the developer has not created signing keys yet: licensing is off
    PUBLIC_KEY_B64 = ""

TRIAL_DAYS = 14      # full use before any licence is entered
WARN_DAYS = 30       # start reminding this many days before the licence runs out
GRACE_DAYS = 7       # full use for this long after it runs out, with a daily warning


def enabled():
    return bool(PUBLIC_KEY_B64)


def _machine_id():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
            return str(winreg.QueryValueEx(k, "MachineGuid")[0])
    except Exception:
        pass
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path) as fh:
                v = fh.read().strip()
                if v:
                    return v
        except OSError:
            pass
    return f"{uuid.getnode()}-{platform.node()}"


def machine_code():
    """Short code that identifies this computer, e.g. K7QF-2MXA-9TRD. The developer needs it to make a key."""
    raw = base64.b32encode(hashlib.sha256(("shop-app|" + _machine_id()).encode()).digest()).decode()[:12]
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:12]}"


# ---------------------------------------------------------------- the licence record kept on this computer
# The shop's data file can be opened and edited with free tools, and the whole data folder can be deleted. So the three
# facts a licence depends on (when the app first ran here, the latest date it ran, and that this copy is licensed) are
# also kept in a small sealed record outside the data folder. Changing one place alone achieves nothing.
_REG = r"Software\PartsMallShop"
_cache = [0.0, None, False]


def _anchor_file():
    custom = os.environ.get("SHOP_ANCHOR_DIR") if not getattr(sys, "frozen", False) else None
    if custom:
        base = custom
    elif os.name == "nt":
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "PartsMallShop")
    else:
        base = os.path.join(os.path.expanduser("~"), ".local", "share", "partsmallshop")
    return os.path.join(base, "licence-record.dat")


def _seal(body):
    key = hashlib.sha256(("pm-record|" + _machine_id() + "|" + PUBLIC_KEY_B64).encode()).digest()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def _pack(d):
    body = json.dumps({k: d.get(k, "") for k in ("first", "last", "licensed", "issued")}, sort_keys=True)
    return base64.b64encode(body.encode()).decode() + "." + _seal(body)


def _unpack(text):
    """(record, damaged). A record that does not carry the right seal for this computer counts as damaged."""
    try:
        b, _, sig = text.strip().partition(".")
        body = base64.b64decode(b).decode()
        if not hmac.compare_digest(sig, _seal(body)):
            return None, True
        d = json.loads(body)
        dt.date.fromisoformat(d["first"])
        dt.date.fromisoformat(d["last"])
        return d, False
    except Exception:
        return None, True


def _places():
    out = []
    try:
        with open(_anchor_file(), encoding="utf-8") as fh:
            out.append(fh.read())
    except OSError:
        pass
    if os.name == "nt" and not os.environ.get("SHOP_ANCHOR_DIR"):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG) as k:
                out.append(str(winreg.QueryValueEx(k, "record")[0]))
        except Exception:
            pass
    return out


def record_read():
    """(record or None, damaged). Kept in memory for a few seconds so pages stay fast."""
    if time.time() - _cache[0] < 20:
        return _cache[1], _cache[2]
    got, damaged = None, False
    for text in _places():
        d, bad = _unpack(text)
        damaged = damaged or bad
        if d:
            got = d if not got else dict(first=min(got["first"], d["first"]), last=max(got["last"], d["last"]), licensed=got["licensed"] or d["licensed"],
                                         issued=max(got.get("issued", ""), d.get("issued", "")))
    _cache[:] = [time.time(), got, damaged]
    return got, damaged


def record_forget():
    _cache[0] = 0.0


def record_touch(today, installed_db="", last_db=""):
    """Called once a day: brings the record up to date and returns it. Never moves the first date later or the last date earlier."""
    if not enabled():
        return None
    old, _ = record_read()
    t = today.isoformat()
    def ok(v):
        try:
            return dt.date.fromisoformat(v or "") and v
        except ValueError:
            return ""
    firsts = [v for v in (ok(installed_db), old and old["first"], t) if v]
    lasts = [v for v in (ok(last_db), old and old["last"]) if v] + ([t] if not old or t >= max(old["last"], ok(last_db) or "") else [])
    d = dict(first=min(firsts), last=max(lasts) if lasts else t, licensed="1", issued=(old or {}).get("issued", ""))
    _store(d)
    return d


def new_key_entered(details):
    """A key newer than any seen before clears a wrong 'latest date' (for example after the PC clock jumped to a far
    future year and was put right). Entering an old key again changes nothing, so this cannot be used to wind time back.
    Returns the date to store as the latest run date, or None."""
    old, damaged = record_read()
    issued = str(details.get("issued") or "")
    try:
        dt.date.fromisoformat(issued)
    except ValueError:
        return None
    if damaged or not old or issued <= (old.get("issued") or ""):
        return None
    _store(dict(old, last=issued, issued=issued))
    return issued


def _store(d):
    packed = _pack(d)
    try:
        os.makedirs(os.path.dirname(_anchor_file()), exist_ok=True)
        with open(_anchor_file(), "w", encoding="utf-8") as fh:
            fh.write(packed)
    except OSError:
        pass
    if os.name == "nt" and not os.environ.get("SHOP_ANCHOR_DIR"):
        try:
            import winreg
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _REG) as k:
                winreg.SetValueEx(k, "record", 0, winreg.REG_SZ, packed)
        except Exception:
            pass
    _cache[:] = [time.time(), d, False]


def hard_stop(st, today=None):
    """A second, separate answer to 'may this copy still record things?', used where money and stock are saved."""
    if not enabled():
        return bool(getattr(sys, "frozen", False) or st.get("lic_seen") == "1")
    today = today or dt.date.today()
    d, _ = read_key(st.get("licence_key")) if st.get("licence_key") else (None, None)
    if d:
        return (today - dt.date.fromisoformat(d["expires"])).days > GRACE_DAYS
    rec, damaged = record_read()
    first = min([v for v in (st.get("installed_on"), rec and rec["first"]) if v] or [today.isoformat()])
    try:
        return damaged or (today - dt.date.fromisoformat(first)).days >= TRIAL_DAYS
    except ValueError:
        return True


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def read_key(text):
    """Returns (details, problem). details is a dict when the key is genuine, otherwise None with a plain reason."""
    if not enabled():
        return None, "Licensing is not switched on in this copy."
    compact = "".join(str(text or "").split())
    if "." not in compact:
        return None, "That does not look like a licence key. Paste the whole key."
    body, _, sig = compact.partition(".")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY_B64)).verify(_unb64(sig), _unb64(body))
        d = json.loads(_unb64(body).decode("utf-8"))
        dt.date.fromisoformat(d["expires"])
        if not isinstance(d.get("machine"), str):
            raise ValueError
    except Exception:
        return None, "That licence key is not valid. Check that all of it was pasted."
    if d["machine"] != machine_code():
        return None, "That licence key is for a different computer. Send the developer this computer's code."
    return d, None


def state(st, today=None):
    """Where the licence stands today. mode is one of: off, ok, warn, grace, trial, readonly."""
    today = today or dt.date.today()
    s = dict(mode="off", readonly=False, message="", expires=None, days_left=None, shop="", machine=machine_code())
    if not enabled():
        frozen = bool(getattr(__import__("sys"), "frozen", False))
        if frozen or st.get("lic_seen") == "1":     # a licensed copy with its licence file taken out does not become free
            s.update(mode="readonly", readonly=True, message="The licence file is missing from this copy of the app. It is read-only until the developer's copy is put back.")
        return s
    rec, damaged = record_read()
    if damaged:
        s.update(mode="readonly", readonly=True, message="The licence record on this computer was changed outside the app, so the app is read-only. "
                 "Ask the developer for help; your data is safe.")
        return s
    st = dict(st)
    if rec:         # the record outside the data folder wins wherever it is stricter
        st["last_seen"] = max(st.get("last_seen") or "", rec["last"])
        st["installed_on"] = min(st.get("installed_on") or rec["first"], rec["first"])
    try:
        if st.get("last_seen") and dt.date.fromisoformat(st["last_seen"]) > today + dt.timedelta(days=2):
            s.update(mode="readonly", readonly=True, message="This computer's date looks wrong (it is set earlier than the last time the app ran). "
                     "Correct the date and time in Windows, then start the app again.")
            return s
    except ValueError:
        pass
    d, _ = read_key(st.get("licence_key")) if st.get("licence_key") else (None, None)
    if d:
        exp = dt.date.fromisoformat(d["expires"])
        left = (exp - today).days
        s.update(expires=exp, days_left=left, shop=d.get("shop", ""))
        nice = exp.strftime("%d %b %Y")
        if left >= WARN_DAYS:
            s.update(mode="ok")
        elif left >= 0:
            s.update(mode="warn", message=f"The licence runs out on {nice} ({left} day{'s' if left != 1 else ''} left). Ask the developer for a new key.")
        elif left >= -GRACE_DAYS:
            g = GRACE_DAYS + left
            s.update(mode="grace", message=f"The licence ran out on {nice}. The app becomes read-only in {g} day{'s' if g != 1 else ''}. Enter a new key on Settings.")
        else:
            s.update(mode="readonly", readonly=True, message=f"The licence ran out on {nice}. The app is read-only: you can view and export everything, "
                     "but not record anything new. Enter a new key on Settings to carry on.")
        return s
    try:
        installed = dt.date.fromisoformat(st.get("installed_on") or today.isoformat())
    except ValueError:
        installed = today
    left = TRIAL_DAYS - (today - installed).days
    if left > 0:
        s.update(mode="trial", days_left=left, message=f"Trial: {left} day{'s' if left != 1 else ''} left. Enter the licence key on Settings.")
    else:
        s.update(mode="readonly", readonly=True, message="There is no licence key. The app is read-only: you can view and export everything, "
                 "but not record anything new. Enter the licence key on Settings.")
    return s
