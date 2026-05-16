#!/usr/bin/env python3
"""
Hot Wheels Stock Monitor — Railway Cloud Edition
Checks Blinkit, Zepto, Instamart every minute and sends Telegram alerts.
All config comes from environment variables set in Railway dashboard.
"""

import requests
import time
import json
import os
from datetime import datetime

# ─── CONFIG FROM ENVIRONMENT VARIABLES ────────────────────────
# These are set in Railway dashboard — never hardcode secrets here
TG_TOKEN       = os.environ.get("TG_BOT_TOKEN", "")
TG_CHAT_ID     = os.environ.get("TG_CHAT_ID", "")
LATITUDE       = float(os.environ.get("LATITUDE",  "28.5355"))
LONGITUDE      = float(os.environ.get("LONGITUDE", "77.3910"))
CHECK_INTERVAL = int(os.environ.get("CHECK_INTERVAL", "60"))   # seconds
RE_ALERT_AFTER = int(os.environ.get("RE_ALERT_AFTER", "3600")) # 1 hour

SEARCH_TERMS = [
    "Hot Wheels",
    "Hot Wheels Treasure Hunt",
    "Hot Wheels Bone Shaker",
    "Hot Wheels Ferrari",
    "Hot Wheels Lamborghini",
    "Hot Wheels RLC",
    "Hot Wheels Super Treasure Hunt",
]

# ─── STATE FILE (tracks what we've already alerted) ────────────
STATE_FILE = "/tmp/hw_state.json"

def load_state():
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE) as f:
                return json.load(f)
    except Exception:
        pass
    return {"seen": {}}

def save_state(state):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f)
    except Exception:
        pass

def is_new(state, key):
    if key not in state["seen"]:
        return True
    return (time.time() - state["seen"][key]) > RE_ALERT_AFTER

def mark_seen(state, key):
    state["seen"][key] = time.time()

# ─── TELEGRAM ──────────────────────────────────────────────────
def send_telegram(message):
    if not TG_TOKEN or not TG_CHAT_ID:
        print("  ⚠  TG_BOT_TOKEN or TG_CHAT_ID not set in environment")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={
                "chat_id":    TG_CHAT_ID,
                "text":       message,
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
            },
            timeout=10,
        )
        d = r.json()
        if d.get("ok"):
            return True
        print(f"  ✗ TG error: {d.get('description')}")
        return False
    except Exception as e:
        print(f"  ✗ TG failed: {e}")
        return False

def build_alert(platform, name, price, link):
    emoji = {"blinkit": "🟡", "zepto": "🟣", "instamart": "🟠"}.get(platform, "📦")
    ts    = datetime.now().strftime("%d %b %Y, %I:%M %p")
    return (
        f"🚗 <b>Hot Wheels In Stock!</b>\n\n"
        f"{emoji} <b>Platform:</b> {platform.title()}\n"
        f"🎯 <b>Product:</b> {name}\n"
        f"💰 <b>Price:</b> ₹{price}\n"
        f"⏰ {ts} IST\n\n"
        f"🔗 <a href=\"{link}\">View &amp; Order →</a>"
    )

# ─── BLINKIT ───────────────────────────────────────────────────
BL_HEADERS = {
    "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept":          "application/json, text/plain, */*",
    "app_client":      "consumer_web",
    "web_app_version": "1000",
    "Referer":         "https://blinkit.com/",
}

def check_blinkit(state, term):
    found = []
    try:
        url    = "https://blinkit.com/v2/listing"
        params = {
            "search_string": term,
            "start": 0,
            "size":  20,
            "lat":   LATITUDE,
            "lon":   LONGITUDE,
        }
        r    = requests.get(url, params=params, headers=BL_HEADERS, timeout=12)
        data = r.json()

        products = []
        for key in ("objects", "products", "data"):
            if key in data and isinstance(data[key], list):
                products = data[key]
                break
            if key in data and isinstance(data[key], dict):
                for sub in ("objects", "products"):
                    if sub in data[key]:
                        products = data[key][sub]
                        break

        for p in products:
            name     = p.get("name", "") or p.get("product", {}).get("name", "")
            price_v  = p.get("price", 0) or p.get("mrp", 0)
            prod_id  = str(p.get("id", "") or p.get("product_id", name))
            in_stock = p.get("in_stock", True)
            if not name or not in_stock:
                continue
            if "hot wheel" not in name.lower():
                continue
            k = f"blinkit|{prod_id}"
            if is_new(state, k):
                link = f"https://blinkit.com/s/?q={requests.utils.quote(name)}"
                found.append((k, name, str(price_v), "blinkit", link))
    except Exception as e:
        print(f"  Blinkit error: {e}")
    return found

# ─── ZEPTO ─────────────────────────────────────────────────────
ZP_HEADERS = {
    "User-Agent":   "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept":       "application/json",
    "Content-Type": "application/json",
    "Referer":      "https://www.zeptonow.com/",
}

def check_zepto(state, term):
    found = []
    try:
        url  = "https://api.zeptonow.com/api/v3/search"
        body = {
            "query":       term,
            "pageNumber":  0,
            "pageSize":    20,
            "intent":      False,
            "userSession": {"lat": LATITUDE, "lon": LONGITUDE},
        }
        r    = requests.post(url, json=body, headers=ZP_HEADERS, timeout=12)
        data = r.json()

        items = []
        for section in data.get("layout", []):
            items.extend(section.get("items", []))
            for widget in section.get("data", {}).get("resolver", {}).get("data", {}).get("sections", []):
                items.extend(widget.get("items", []))
        if not items:
            items = data.get("items", data.get("products", []))

        for item in items:
            prod     = item.get("productResponse", item)
            name     = prod.get("name", "")
            price_v  = prod.get("sellingPrice", 0) or prod.get("mrp", 0)
            prod_id  = str(prod.get("productId", "") or prod.get("id", name))
            avail    = prod.get("available", True)
            if not name or not avail:
                continue
            if "hot wheel" not in name.lower():
                continue
            price_display = int(price_v / 100) if price_v > 1000 else price_v
            k = f"zepto|{prod_id}"
            if is_new(state, k):
                link = f"https://www.zeptonow.com/search?query={requests.utils.quote(name)}"
                found.append((k, name, str(price_display), "zepto", link))
    except Exception as e:
        print(f"  Zepto error: {e}")
    return found

# ─── INSTAMART ─────────────────────────────────────────────────
IM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Accept":     "application/json",
    "Referer":    "https://www.swiggy.com/instamart",
}

def check_instamart(state, term):
    found = []
    try:
        url    = "https://www.swiggy.com/api/instamart/search"
        params = {
            "pageNumber": 0,
            "limit":      20,
            "query":      term,
            "lat":        LATITUDE,
            "lng":        LONGITUDE,
        }
        r    = requests.get(url, params=params, headers=IM_HEADERS, timeout=12)
        data = r.json()

        items = []
        for widget in data.get("data", {}).get("widgets", []):
            items.extend(widget.get("data", {}).get("items", []))
        if not items:
            items = data.get("items", data.get("products", []))

        for item in items:
            name    = item.get("display", {}).get("name", "") or item.get("name", "")
            vars_   = item.get("variations", [{}])
            price_v = vars_[0].get("price", {}).get("offer", 0) if vars_ else item.get("price", 0)
            prod_id = str(item.get("id", "") or item.get("productId", name))
            in_stk  = item.get("inStock", True)
            if not name or not in_stk:
                continue
            if "hot wheel" not in name.lower():
                continue
            price_display = int(price_v / 100) if price_v > 1000 else price_v
            k = f"instamart|{prod_id}"
            if is_new(state, k):
                link = f"https://www.swiggy.com/instamart/search?query={requests.utils.quote(name)}"
                found.append((k, name, str(price_display), "instamart", link))
    except Exception as e:
        print(f"  Instamart error: {e}")
    return found

# ─── MAIN LOOP ─────────────────────────────────────────────────
def run_check(state, check_num):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] Check #{check_num}", flush=True)
    total = 0

    for term in SEARCH_TERMS:
        for fn, platform in [(check_blinkit, "blinkit"), (check_zepto, "zepto"), (check_instamart, "instamart")]:
            results = fn(state, term)
            for (k, name, price, plat, link) in results:
                total += 1
                print(f"  ✅ {name} — {plat.title()} ₹{price}", flush=True)
                msg  = build_alert(plat, name, price, link)
                sent = send_telegram(msg)
                if sent:
                    print(f"     📩 Telegram sent!", flush=True)
                mark_seen(state, k)
            time.sleep(0.4)

    if total == 0:
        print(f"  — Nothing new found", flush=True)

    save_state(state)

def main():
    print("=" * 50, flush=True)
    print("  🚗  Hot Wheels Monitor — Cloud Edition", flush=True)
    print(f"  Location : {LATITUDE}, {LONGITUDE}", flush=True)
    print(f"  Interval : every {CHECK_INTERVAL}s", flush=True)
    print(f"  Telegram : {'✅ configured' if TG_TOKEN else '❌ NOT SET'}", flush=True)
    print("=" * 50, flush=True)

    # Send startup message
    if TG_TOKEN and TG_CHAT_ID:
        send_telegram(
            f"🚗 <b>Hot Wheels Monitor started!</b>\n\n"
            f"✅ Checking every {CHECK_INTERVAL} seconds\n"
            f"📍 Location: {LATITUDE}, {LONGITUDE}\n"
            f"🔍 Monitoring {len(SEARCH_TERMS)} search terms\n\n"
            f"You'll get an alert the moment stock is found!"
        )

    state     = load_state()
    check_num = 0

    while True:
        check_num += 1
        try:
            run_check(state, check_num)
        except Exception as e:
            print(f"  ✗ Error: {e}", flush=True)
        time.sleep(CHECK_INTERVAL)

if __name__ == "__main__":
    main()
