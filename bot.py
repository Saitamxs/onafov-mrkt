import os, json, time, hmac, hashlib, sqlite3, threading, requests
from urllib.parse import parse_qsl
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

TOKEN = os.environ["BOT_TOKEN"]
APP_URL = (os.getenv("APP_URL") or os.getenv("RENDER_EXTERNAL_URL")          # адрес хостинга
           or "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"])
ADMINS = {int(x) for x in os.getenv("ADMINS", "6805568870,8290021435").split(",")}
RELAY_ID = int(os.getenv("RELAY_ID", "9248454168"))  # аккаунт, принимающий NFT
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")

db = sqlite3.connect(os.getenv("DB_PATH", "market.db"), check_same_thread=False, isolation_level=None)
db.executescript("""
CREATE TABLE IF NOT EXISTS gifts(id TEXT PRIMARY KEY, owner INTEGER, name TEXT, stars INTEGER, price INTEGER, status TEXT);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, bal INTEGER NOT NULL DEFAULT 0, deals INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS deps(hash TEXT PRIMARY KEY);
""")
for col in ("meta", "descr"):
    try:
        db.execute(f"ALTER TABLE gifts ADD COLUMN {col} TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass                                   # колонка уже есть
WALLET = os.getenv("WALLET", "UQCS8c2OxjeJEwxfL9OxinLLJMgA6IH6K3yMKWndQ2TTpsVW")
lock = threading.RLock()

def q(sql, *a):
    with lock:
        return db.execute(sql, a).fetchall()

def kv(k, v=None):
    if v is None:
        r = q("SELECT v FROM kv WHERE k=?", k)
        return r[0][0] if r else ""
    q("INSERT OR REPLACE INTO kv VALUES(?,?)", k, str(v))

def call(method, **p):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=p, timeout=40).json()
    if not r["ok"]:
        raise RuntimeError(r["description"])
    return r["result"]

def say(chat, text):
    try:
        call("sendMessage", chat_id=chat, text=text)
    except Exception as e:
        print("sendMessage:", type(e).__name__)

def notify(text):
    for a in ADMINS:
        say(a, text)

def user(uid):
    q("INSERT OR IGNORE INTO users(id) VALUES(?)", uid)
    return q("SELECT bal, deals FROM users WHERE id=?", uid)[0]

def auth(init):
    d = dict(parse_qsl(init))
    h = d.pop("hash", "")
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    s = "\n".join(f"{k}={d[k]}" for k in sorted(d))
    good = hmac.new(secret, s.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good.encode(), h.encode()) or time.time() - int(d["auth_date"]) > 86400:
        raise PermissionError
    return json.loads(d["user"])["id"]

def send_gift(gid, to, stars):
    p = {"business_connection_id": kv("conn"), "owned_gift_id": gid, "new_owner_chat_id": to}
    if stars:
        p["star_count"] = stars
    call("transferGift", **p)

def action(uid, a):
    kind, gid = a.get("do"), a.get("id")
    if kind == "list":
        return state(uid)
    with lock:
        r = q("SELECT owner, price, status, stars, name FROM gifts WHERE id=?", gid)
        if not r:
            return {"error": "Подарок не найден"}
        owner, price, status, stars, name = r[0]
        if kind == "sell" and owner == uid and status == "held":
            new = round(float(a["price"]) * 100)
            if not 10 <= new <= 100_000_000:
                return {"error": "Цена от 0.1 до 1 000 000 TON"}
            q("UPDATE gifts SET price=?, status='sale', descr=? WHERE id=?", new, str(a.get("desc", ""))[:200], gid)
        elif kind == "cancel" and owner == uid and status == "sale":
            q("UPDATE gifts SET status='held' WHERE id=?", gid)
        elif (kind == "buy" and status == "sale" and owner != uid) or (kind == "take" and owner == uid and status == "held"):
            cost = price if kind == "buy" else 0
            if user(uid)[0] < cost:
                return {"error": "Не хватает средств"}
            q("UPDATE users SET bal=bal-? WHERE id=?", cost, uid)
            q("UPDATE gifts SET status='moving' WHERE id=?", gid)
            try:
                send_gift(gid, uid, stars)
            except RuntimeError as e:          # Telegram отказал: всё возвращаем
                q("UPDATE users SET bal=bal+? WHERE id=?", cost, uid)
                q("UPDATE gifts SET status=? WHERE id=?", status, gid)
                print("transferGift:", e)
                return {"error": "Передача не прошла. Напишите боту /start и повторите"}
            except Exception:                  # ответ неизвестен: решает админ
                q("UPDATE gifts SET status='stuck' WHERE id=?", gid)
                notify( f"Проверьте вручную: {name}, получатель {uid}, сумма {cost / 100} TON")
                return {"error": "Сделка на проверке у поддержки"}
            q("UPDATE gifts SET status='sent' WHERE id=?", gid)
            if kind == "buy":
                q("UPDATE users SET bal=bal+?, deals=deals+1 WHERE id=?", price, owner)
                q("UPDATE users SET deals=deals+1 WHERE id=?", uid)
                say(owner, f"Продано: {name} за {price / 100} TON")
        else:
            return {"error": "Действие недоступно"}
    return state(uid)

def state(uid):
    bal, deals = user(uid)
    rows = q("SELECT id, name, price, status, owner, meta, descr FROM gifts WHERE status='sale' OR (owner=? AND status='held')", uid)
    return {"relay": kv("relay") or "onafovmrkt_bank", "wallet": WALLET, "uid": uid, "bal": bal / 100, "deals": deals,
            "gifts": [{"id": i, "name": n, "price": (p or 0) / 100, "status": s, "mine": o == uid, "meta": json.loads(m or "{}"), "desc": d or ""} for i, n, p, s, o, m, d in rows]}

class Web(BaseHTTPRequestHandler):
    timeout = 20
    def reply(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/tonconnect-manifest.json"):
            return self.reply(200, json.dumps({"url": APP_URL, "name": "Onafov MRKT",
                "iconUrl": "https://ton.org/download/ton_symbol.png"}).encode())
        with open(FILE, "rb") as f:
            self.reply(200, f.read(), "text/html")

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n < 5000:
                raise ValueError
            body = json.loads(self.rfile.read(n))
            res, code = action(auth(self.headers.get("X-Init-Data", "")), body), 200
        except PermissionError:
            res, code = {"error": "Откройте приложение заново из Telegram"}, 401
        except Exception as e:
            print("api:", type(e).__name__)
            res, code = {"error": "Неверный запрос"}, 400
        self.reply(code, json.dumps(res).encode())

def check_gifts():
    with lock:
        offset = ""
        while True:
            res = call("getBusinessAccountGifts", business_connection_id=kv("conn"), offset=offset, limit=100)
            for g in res["gifts"]:
                gid, sender = g.get("owned_gift_id"), g.get("sender_user", {}).get("id")
                if g["type"] != "unique" or not gid:
                    continue
                u = g["gift"]
                col = u.get("backdrop", {}).get("colors", {}).get("center_color", 0x2a302c)
                meta = json.dumps({"num": u.get("number"), "title": u.get("base_name"), "color": f"#{col:06x}",
                    **{k: u.get(k, {}).get("name", "") for k in ("model", "symbol", "backdrop")}})
                q("UPDATE gifts SET meta=? WHERE id=?", meta, gid)
                old = q("SELECT status FROM gifts WHERE id=?", gid)
                if old and old[0][0] != "sent":
                    continue
                q("INSERT OR REPLACE INTO gifts(id,owner,name,stars,price,status,meta,descr) VALUES(?,?,?,?,NULL,'held',?,'')",
                  gid, sender, u["name"], g.get("transfer_star_count", 0), meta)
                text = f"Получен подарок {g['gift']['name']}" + ("" if sender else f"\nОтправитель скрыт: /give {gid} ID")
                (say(sender, text) if sender else notify(text))
            offset = res.get("next_offset")
            if not offset:
                return

def handle(u):
    c = u.get("business_connection")
    if c:
        who, on = c["user"], c["is_enabled"]
        name = "@" + who["username"] if who.get("username") else str(who["id"])
        if who["id"] == RELAY_ID:
            kv("conn", c["id"] if on else "")
            if who.get("username"):
                kv("relay", who["username"])
            notify( f"{'Подключено' if on else 'Отключено'}: {name}")
        elif on:                               # чужие аккаунты бот не обслуживает
            say(who["id"], "Этот бот нельзя подключать к вашему аккаунту. Отключите его.")
            notify( f"Чужое подключение отклонено: {name}, ID {who['id']}")
    m = u.get("message")
    if not m or m["chat"]["type"] != "private":
        return
    uid, t = m["from"]["id"], m.get("text", "").split()
    if not t:
        return
    if t[0] == "/start":
        user(uid)
        call("sendMessage", chat_id=uid, text=f"Маркет NFT-подарков. Ваш ID: {uid}",
             reply_markup={"inline_keyboard": [[{"text": "Открыть маркет", "web_app": {"url": APP_URL}}]]})
    elif uid in ADMINS and t[0] == "/add" and len(t) == 3:      # /add ID сумма
        user(int(t[1]))
        q("UPDATE users SET bal=bal+? WHERE id=?", round(float(t[2]) * 100), int(t[1]))
        say(uid, f"Баланс: {user(int(t[1]))[0] / 100} TON")
    elif uid in ADMINS and t[0] == "/give" and len(t) == 3:     # /give ID_подарка ID_владельца
        q("UPDATE gifts SET owner=? WHERE id=? AND status='held'", int(t[2]), t[1])
        say(uid, "Готово")

def check_deposits():
    if not kv("since"):
        kv("since", int(time.time()))         # старые переводы не зачисляем
    key = os.getenv("TONCENTER_KEY")
    r = requests.get("https://toncenter.com/api/v2/getTransactions", params={"address": WALLET, "limit": 100},
                     headers={"X-API-Key": key} if key else {}, timeout=20).json()
    for t in r.get("result", []):
        m, h = t.get("in_msg", {}), t["transaction_id"]["hash"]
        memo, cents = m.get("message", ""), int(m.get("value", 0)) // 10_000_000
        if (not m.get("source") or t.get("out_msgs") or not memo.startswith("dep") or not memo[3:].isdigit()
                or cents < 10 or t["utime"] < int(kv("since"))):
            continue
        with lock:
            if q("SELECT 1 FROM deps WHERE hash=?", h):
                continue
            uid = int(memo[3:])
            user(uid)
            db.execute("BEGIN")
            q("INSERT INTO deps VALUES(?)", h)
            q("UPDATE users SET bal=bal+? WHERE id=?", cents, uid)
            db.execute("COMMIT")
        say(uid, f"Баланс пополнен на {cents / 100} TON")

def poll():
    last = paid = 0
    while True:
        try:
            for u in call("getUpdates", offset=int(kv("offset") or 0), timeout=10,
                          allowed_updates=["message", "business_connection"]):
                kv("offset", u["update_id"] + 1)
                try:
                    handle(u)
                except Exception as e:
                    print("update:", type(e).__name__)
            if time.time() - paid > 30:
                paid = time.time()
                check_deposits()
            if kv("conn") and time.time() - last > 15:
                last = time.time()
                check_gifts()
        except Exception as e:
            print("poll:", type(e).__name__)
            time.sleep(5)

if __name__ == "__main__":
    threading.Thread(target=poll, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), Web).serve_forever()
