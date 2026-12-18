"""Sample data so the app can be explored before real use. Everything here is made up."""
import random, datetime as dt
from werkzeug.security import generate_password_hash
import secrets
import core

BASE = [
 ("2510003010", "WATER PUMP", "Cooling", 300, "WP-G4LA", [("HYUNDAI", "I10", "I10 11 G4LA 1.2"), ("HYUNDAI", "GRAND I10", "GRAND I10 14 G4LA 1.2"), ("HYUNDAI", "I20", "I20 12 G4LA 1.2"), ("KIA", "PICANTO", "PICANTO 11 G4LA 1.2")], ["ORIGINAL", "OEM", "NG", "SEBOM"]),
 ("2510003011", "WATER PUMP", "Cooling", 310, "WP-G4LA", [("HYUNDAI", "I20", "I20 15 G4LC 1.4"), ("HYUNDAI", "I20", "I20 18 G4LC 1.4"), ("KIA", "RIO", "RIO 17 G4LC 1.4")], ["OEM", "GP"]),
 ("2550026100", "THERMOSTAT", "Cooling", 110, "", [("HYUNDAI", "ACCENT", "ACCENT 06 G4ED 1.6"), ("KIA", "RIO", "RIO 06 G4ED 1.6")], ["OEM", "NG"]),
 ("2630035505", "OIL FILTER", "Filters", 45, "", [("HYUNDAI", "I10", "I10 11 G4LA 1.2"), ("HYUNDAI", "I20", "I20 12 G4LA 1.2"), ("HYUNDAI", "ACCENT", "ACCENT 12 G4FC 1.6"), ("KIA", "RIO", "RIO 12 G4FA 1.4"), ("KIA", "PICANTO", "PICANTO 11 G4LA 1.2")], ["ORIGINAL", "OEM", "SEBOM"]),
 ("281131R100", "AIR FILTER", "Filters", 85, "", [("HYUNDAI", "ACCENT", "ACCENT 12 G4FC 1.6"), ("KIA", "RIO", "RIO 12 G4FA 1.4")], ["ORIGINAL", "NG"]),
 ("319224H001", "FUEL FILTER", "Filters", 140, "", [("HYUNDAI", "H100", "H100 08 D4BB 2.6"), ("KIA", "K2700", "K2700 06 J2 2.7")], ["OEM", "ATC"]),
 ("971332E210", "CABIN FILTER", "Filters", 95, "", [("HYUNDAI", "TUCSON", "TUCSON 10 G4KD 2.0"), ("KIA", "SPORTAGE", "SPORTAGE 11 G4KD 2.0")], ["OEM", "GP"]),
 ("581010XA01", "BRAKE PAD FRONT", "Brakes", 240, "", [("HYUNDAI", "I10", "I10 11 G4LA 1.2"), ("KIA", "PICANTO", "PICANTO 11 G4LA 1.2")], ["ORIGINAL", "OEM", "NG"]),
 ("581011RA00", "BRAKE PAD FRONT", "Brakes", 270, "", [("HYUNDAI", "I20", "I20 12 G4LA 1.2"), ("HYUNDAI", "ACCENT", "ACCENT 12 G4FC 1.6"), ("KIA", "RIO", "RIO 12 G4FA 1.4")], ["OEM", "SEBOM", "GP"]),
 ("583022SA30", "BRAKE PAD REAR", "Brakes", 290, "", [("HYUNDAI", "TUCSON", "TUCSON 10 G4KD 2.0"), ("KIA", "SPORTAGE", "SPORTAGE 11 G4KD 2.0")], ["ORIGINAL", "OEM"]),
 ("1884611070", "SPARK PLUG", "Engine", 38, "", [("HYUNDAI", "I10", "I10 11 G4LA 1.2"), ("HYUNDAI", "I20", "I20 15 G4LC 1.4"), ("KIA", "RIO", "RIO 17 G4LC 1.4")], ["ORIGINAL", "NG"]),
 ("2431226050", "TIMING BELT", "Engine", 330, "", [("HYUNDAI", "ACCENT", "ACCENT 06 G4ED 1.6"), ("KIA", "RIO", "RIO 06 G4ED 1.6")], ["OEM", "GP", "ATC"]),
 ("2521203050", "FAN BELT", "Engine", 95, "", [("HYUNDAI", "I10", "I10 11 G4LA 1.2"), ("KIA", "PICANTO", "PICANTO 11 G4LA 1.2")], ["OEM", "GP"]),
 ("546511R000", "SHOCK ABSORBER FRONT", "Suspension", 620, "", [("HYUNDAI", "ACCENT", "ACCENT 12 G4FC 1.6")], ["ORIGINAL", "OEM"]),
 ("548301G000", "STABILISER LINK", "Suspension", 120, "", [("HYUNDAI", "I20", "I20 12 G4LA 1.2"), ("HYUNDAI", "ACCENT", "ACCENT 12 G4FC 1.6"), ("KIA", "RIO", "RIO 12 G4FA 1.4")], ["OEM", "SEBOM"]),
 ("2730126640", "IGNITION COIL", "Electrical", 420, "", [("HYUNDAI", "ACCENT", "ACCENT 06 G4ED 1.6"), ("KIA", "RIO", "RIO 06 G4ED 1.6")], ["ORIGINAL", "NG"]),
 ("3711022AH0", "BATTERY 12V", "Electrical", 950, "", [("HYUNDAI", "I10", "I10 11 G4LA 1.2"), ("HYUNDAI", "I20", "I20 12 G4LA 1.2"), ("KIA", "RIO", "RIO 12 G4FA 1.4")], ["OEM"]),
 ("983501R000", "WIPER BLADE SET", "Body", 120, "", [("HYUNDAI", "ACCENT", "ACCENT 12 G4FC 1.6"), ("KIA", "RIO", "RIO 12 G4FA 1.4")], ["OEM", "GP"]),
]
BRAND_F = {"ORIGINAL": 1.45, "OEM": 1.0, "NG": 0.85, "SEBOM": 0.75, "GP": 0.65, "ATC": 0.7}
BRAND_POP = {"ORIGINAL": 0.6, "OEM": 1.6, "NG": 1.0, "SEBOM": 0.9, "GP": 1.1, "ATC": 0.6}
# how busy each category is in each month (Jan..Dec): cooling and batteries swing with the seasons
SEASON = {"Cooling": [1.9, 1.7, 1.2, 0.8, 0.6, 0.5, 0.5, 0.6, 0.9, 1.3, 1.7, 2.0],
          "Electrical": [0.8, 0.8, 0.9, 1.0, 1.4, 1.9, 2.0, 1.6, 1.0, 0.8, 0.8, 0.8],
          "Body": [1.6, 1.5, 1.2, 0.8, 0.6, 0.5, 0.5, 0.6, 0.9, 1.3, 1.6, 1.7]}
POP = {"OIL FILTER": 3.2, "AIR FILTER": 1.6, "SPARK PLUG": 2.2, "BRAKE PAD FRONT": 1.5, "WATER PUMP": 0.9, "FUEL FILTER": 0.9,
       "FAN BELT": 0.9, "CABIN FILTER": 0.7, "THERMOSTAT": 0.6, "STABILISER LINK": 0.6, "BRAKE PAD REAR": 0.6, "TIMING BELT": 0.5,
       "WIPER BLADE SET": 0.7, "IGNITION COIL": 0.35, "SHOCK ABSORBER FRONT": 0.3, "BATTERY 12V": 0.3}


def load(c):
    rnd = random.Random(26)
    st = core.get_settings(c)
    vat = core.sale_vat(st)
    today = dt.date.today()
    users = [1]
    for name in ("Thandi (sample)", "Sipho (sample)"):
        users.append(c.execute("INSERT INTO users(name,username,pw_hash,role,active) VALUES(?,?,?,'assistant',0)",
                               (name, "sample_" + name.split()[0].lower(), generate_password_hash(secrets.token_hex(16)))).lastrowid)
    sup1 = c.execute("INSERT INTO suppliers(name,contact,phone,email,lead_days,notes) VALUES(?,?,?,?,?,?)",
                     ("Parts Mall", "Dealer desk", "", "", 2, "Main supplier. Order on the dealer portal.")).lastrowid
    sup2 = c.execute("INSERT INTO suppliers(name,contact,phone,email,lead_days,notes) VALUES(?,?,?,?,?,?)",
                     ("Sample Second Supplier", "", "", "", 5, "Made-up supplier for the demo.")).lastrowid
    parts = []
    for pn, name, cat, cost, grp, fits, brands in BASE:
        for mk, md, en in fits:
            c.execute("INSERT INTO fitment(part_number,make,model,engine) VALUES(?,?,?,?)", (pn, mk, md, en))
        for b in brands:
            cst = round(cost * BRAND_F[b])
            price = round(cst * rnd.choice([1.5, 1.55, 1.6, 1.45]) * (1 + vat) / 5) * 5
            fno = pn if b == "ORIGINAL" else {"OEM": "AT-", "NG": "99-", "SEBOM": "AC-", "GP": "GP-", "ATC": "TC-"}[b] + pn[:5] + "-" + pn[5:]
            pid = c.execute("INSERT INTO parts(part_number,name,brand,factory_number,interchange_group,category,supplier_id,cost,price,reorder_level,shelf,tracked)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?,?,1)", (pn, name, b, fno, grp, cat, sup1 if b != "ATC" else sup2, cst, price,
                                                                3 if cst < 150 else 2, f"{cat[0]}{rnd.randint(1, 6)}")).lastrowid
            parts.append(dict(id=pid, pn=pn, name=name, brand=b, cat=cat, cost=cst, price=price,
                              low=core.lowest_price(cst, price, st), floor=core.cost_floor(cst, st), net=core.net_cost(cst, st), pop=POP[name] * BRAND_POP[b], stock=0, on_order=[]))
    untracked = {parts[-1]["id"], parts[-4]["id"]}
    slow = {parts[20]["id"], parts[27]["id"]}
    start = today - dt.timedelta(days=420)
    day = start
    for p in parts:  # opening delivery
        if p["id"] not in untracked:
            p["stock"] = rnd.randint(4, 10) if p["cost"] < 400 else rnd.randint(2, 4)
            core.move(c, p["id"], p["stock"], "count", "Opening count", 1, start.isoformat() + " 08:00:00")
    oid_open = []
    while day <= today:
        ts0 = day.isoformat()
        for p in parts:  # deliveries arriving today
            for arr in [a for a in p["on_order"] if a[0] == day]:
                p["stock"] += arr[1]
                core.move(c, p["id"], arr[1], "receive", f"order:{arr[2]}", 1, ts0 + " 09:15:00")
                c.execute("UPDATE order_lines SET qty_received=qty WHERE order_id=? AND part_id=?", (arr[2], p["id"]))
                c.execute("UPDATE orders SET status='Received', received_date=? WHERE id=?", (ts0, arr[2]))
                p["on_order"].remove(arr)
        if day.weekday() == 0 and day < today - dt.timedelta(days=9):  # weekly restock order
            need = [p for p in parts if p["id"] not in untracked and p["id"] not in slow and not p["on_order"] and p["stock"] <= (6 if p["cost"] < 150 else 3)]
            for sup in (sup1, sup2):
                mine = [p for p in need if (sup == sup2) == (p["brand"] == "ATC")]
                if not mine:
                    continue
                lead = 2 if sup == sup1 else 5
                arrive = day + dt.timedelta(days=lead)
                oid = c.execute("INSERT INTO orders(supplier_id,order_date,expected_date,invoice_no,created_by) VALUES(?,?,?,?,1)",
                                (sup, ts0, arrive.isoformat(), f"INV{rnd.randint(10000, 99999)}")).lastrowid
                for p in mine:
                    qty = rnd.choice([8, 10, 12]) if p["cost"] < 150 else rnd.choice([3, 4, 5])
                    c.execute("INSERT INTO order_lines(order_id,part_id,qty,unit_cost) VALUES(?,?,?,?)", (oid, p["id"], qty, p["cost"]))
                    p["on_order"].append((arrive, qty, oid))
        if day.weekday() < 6:
            base_n = 10 if day.weekday() < 5 else 13
            for _ in range(max(1, int(rnd.gauss(base_n, 2)))):
                weights = [p["pop"] * SEASON.get(p["cat"], [1] * 12)[day.month - 1] * (0.02 if p["id"] in slow else 1) for p in parts]
                p = rnd.choices(parts, weights)[0]
                qty = rnd.choice([1, 1, 1, 2, 4]) if p["name"] == "SPARK PLUG" else rnd.choice([1, 1, 1, 1, 2])
                tracked = p["id"] not in untracked
                if tracked and p["stock"] < qty:
                    if rnd.random() < 0.5 and day > today - dt.timedelta(days=80):
                        c.execute("INSERT INTO misses(ts,part_id,query,user_id) VALUES(?,?,'',?)", (ts0 + " 11:00:00", p["id"], rnd.choice(users)))
                    continue
                disc = rnd.choice([0, 0, 0, 0, 0, 0, 0, 0.05, 0.05, 0.08, 0.10, 0.15])
                price = round(p["price"] * (1 - disc) / 5) * 5
                flag = core.price_flag(price, p["floor"], p["low"])
                u = rnd.choices(users, [1, 4, 3])[0]
                ts = f"{ts0} {rnd.randint(8, 16):02d}:{rnd.randint(0, 59):02d}:00"
                sid = c.execute("INSERT INTO sales(ts,user_id,payment,reason) VALUES(?,?,?,?)",
                                (ts, u, rnd.choices(["Cash", "Card", "EFT"], [5, 4, 1])[0],
                                 rnd.choice(["Regular customer", "Bought three items", "Price match"]) if flag != "OK" else "")).lastrowid
                lid = c.execute("INSERT INTO sale_lines(sale_id,part_id,qty,price,full_price,cost,flag,vat) VALUES(?,?,?,?,?,?,?,?)",
                                (sid, p["id"], qty, price, p["price"], p["net"], flag, vat)).lastrowid
                if tracked and rnd.random() < 0.012 and day < today:      # the odd customer return a few days later
                    back = day + dt.timedelta(days=rnd.randint(1, 5))
                    if back <= today:
                        good = rnd.random() < 0.7
                        rid = c.execute("INSERT INTO returns(ts,sale_id,user_id,approved_by,refund_method,reason) VALUES(?,?,?,1,?,?)",
                                        (back.isoformat() + " 10:30:00", sid, u, "Cash", "Wrong part for the car" if good else "Faulty out of the box")).lastrowid
                        c.execute("INSERT INTO return_lines(return_id,sale_line_id,part_id,qty,price,cost,vat,restock,faulty_status) VALUES(?,?,?,?,?,?,?,?,?)",
                                  (rid, lid, p["id"], 1, price, p["net"], vat, 1 if good else 0, "" if good else rnd.choice(["Holding", "Sent to supplier"])))
                        if good:
                            p["stock"] += 1
                            core.move(c, p["id"], 1, "return", f"return:{rid}", u, back.isoformat() + " 10:30:00")
                if tracked:
                    p["stock"] -= qty
                    core.move(c, p["id"], -qty, "sale", f"sale:{sid}", u, ts)
        if day.day == 1:
            for cat, desc, amt, by in (("Rent", "Shop rent", 6500, "EFT"), ("Telephone & internet", "Internet and phone", 950, "EFT"),
                                       ("Bank charges", "Card machine and bank fees", 480, "EFT"), ("Insurance", "Shop insurance", 780, "EFT")):
                c.execute("INSERT INTO expenses(date,category,description,amount,paid_by,user_id) VALUES(?,?,?,?,?,1)", (ts0, cat, desc, amt, by))
        if day.day == 20:
            c.execute("INSERT INTO expenses(date,category,description,amount,paid_by,user_id) VALUES(?,?,?,?,?,1)",
                      (ts0, "Electricity & water", "Municipal account", 1250 + rnd.randint(0, 400), "EFT"))
        if day.day == 25:
            c.execute("INSERT INTO expenses(date,category,description,amount,paid_by,user_id) VALUES(?,?,?,?,?,1)", (ts0, "Wages", "Shop assistants", 7000, "EFT"))
        if day.day in (8, 22):
            c.execute("INSERT INTO expenses(date,category,description,amount,paid_by,user_id) VALUES(?,?,?,?,?,1)", (ts0, "Transport & fuel", "Collecting stock", 450, "Card"))
        day += dt.timedelta(days=1)
    c.execute("UPDATE parts SET tracked=0 WHERE id IN (%s)" % ",".join(str(i) for i in untracked))
    c.execute("DELETE FROM stock_moves WHERE part_id IN (%s)" % ",".join(str(i) for i in untracked))
    # open orders so the home page has something to say
    low = sorted([p for p in parts if p["id"] not in untracked and p["id"] not in slow and not p["on_order"]], key=lambda p: p["stock"])
    for sup, picks, od, exp in ((sup1, low[:5], today - dt.timedelta(days=2), today), (sup2, low[5:7], today - dt.timedelta(days=8), today - dt.timedelta(days=2)),
                                (sup1, low[7:10], today - dt.timedelta(days=1), today + dt.timedelta(days=1))):
        oid = c.execute("INSERT INTO orders(supplier_id,order_date,expected_date,created_by) VALUES(?,?,?,1)", (sup, od.isoformat(), exp.isoformat())).lastrowid
        for p in picks:
            c.execute("INSERT INTO order_lines(order_id,part_id,qty,unit_cost) VALUES(?,?,?,?)", (oid, p["id"], 6 if p["cost"] < 150 else 3, p["cost"]))
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for text, due in (("Phone Parts Mall about the late delivery", today.isoformat()), ("Count the oil filters on shelf F2", None),
                      ("Put new price labels on the brake pads", (today + dt.timedelta(days=3)).isoformat())):
        c.execute("INSERT INTO todos(text,due,created_by,created_at) VALUES(?,?,1,?)", (text, due, now))
    for qy in ("ELANTRA CLUTCH KIT", "ELANTRA CLUTCH KIT", "CV JOINT I20", "H100 GLOW PLUG", "CV JOINT I20", "CV JOINT I20"):
        c.execute("INSERT INTO misses(ts,part_id,query,user_id) VALUES(?,?,?,?)", (now, None, qy, 1))
    c.execute("UPDATE expenses SET vat=?, ref='INV-' || substr(date,3,2) || substr(date,6,2) WHERE category IN ('Rent','Telephone & internet','Insurance')", (vat,))
    c.execute("UPDATE settings SET value='4123456789' WHERE key='vat_number' AND value=''")
    c.execute("UPDATE settings SET value='1' WHERE key='demo'")
    c.commit()
