#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ladder_manager.py — 3 ไม้ / 3 TP / เมื่อ TP ใดถูก ให้เลื่อน SL ไม้ที่เหลือมาจุดทุน เรียงกันไป"""
import os, sys, json, time, datetime as dt, urllib.request
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
STATE = os.path.join(BASE, "ladder_state.json")
LOG = os.path.join(BASE, "ladder.log")
LOTS = float(os.environ.get("LINE_LADDER_LOTS", "0.01"))
POLL = float(os.environ.get("LINE_LADDER_POLL", "3"))
BE_OFFSET = float(os.environ.get("LINE_LADDER_BE_OFFSET", "0.10"))
MAGIC = 20261118


def log(m):
    line = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {m}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def cfg():
    d = {}
    for ln in open(os.path.join(BASE, "config.yaml"), encoding="utf-8"):
        s = ln.split("#")[0]
        if ":" in s:
            k, v = s.split(":", 1)
            d[k.strip()] = v.strip().strip('"').strip("'")
    return d


def send_tg(text):
    c = cfg()
    t, chat = c.get("telegram_bot_token"), c.get("telegram_chat_id")
    if not t or not chat:
        return False
    try:
        data = json.dumps({"chat_id": chat, "text": text}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{t}/sendMessage",
                                     data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r).get("ok", False)
    except Exception as e:
        log(f"TG err {str(e)[:150]}")
        return False


def init():
    import MetaTrader5 as mt5
    if not mt5.initialize():
        log("MT5 initialize ล้มเหลว")
        return None
    return mt5


def pick_type(m, sym, side, price):
    tick = m.symbol_info_tick(sym)
    ref = (tick.ask if tick else 0.0) if side == "BUY" else (tick.bid if tick else 0.0)
    if side == "BUY":
        return m.ORDER_TYPE_BUY_LIMIT if price < ref else m.ORDER_TYPE_BUY_STOP
    return m.ORDER_TYPE_SELL_LIMIT if price > ref else m.ORDER_TYPE_SELL_STOP


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return []


def save_state(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def place(sig, notify=True):
    """วาง 3 pending order: ราคา lo/mid/hi · TP1/TP2/TP3 · SL เดิมทั้งหมด"""
    m = init()
    if m is None:
        return []
    sym = "XAUUSD" if sig["symbol"] in ("XAUUSD", "XAU", "GOLD") else sig["symbol"]
    info = m.symbol_info(sym)
    if info is None:
        log(f"ไม่มี symbol {sym}")
        m.shutdown()
        return []
    digits = info.digits
    lo, hi = sig["entry_lo"], sig["entry_hi"]
    tps = list(sig.get("tps") or [])
    while len(tps) < 3:
        tps.append(tps[-1] if tps else lo)
    prices = [round(lo + i * (hi - lo) / 2.0, digits) for i in range(3)]
    sl = float(sig["sl"])
    side = sig["side"].upper()
    tickets = []
    for i, px in enumerate(prices):
        req = {"action": m.TRADE_ACTION_PENDING, "symbol": sym, "volume": LOTS,
               "type": pick_type(m, sym, side, px), "price": px,
               "sl": sl, "tp": float(tps[i]), "deviation": 20, "magic": MAGIC,
               "comment": f"JSTradeDesk-ladder{i+1}"}
        r = m.order_send(req)
        if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
            tickets.append(r.order)
            log(f"วางไม้{i+1} ticket {r.order} @ {px} SL {sl} TP {tps[i]}")
        else:
            log(f"วางไม้{i+1} ล้มเหลว {getattr(r,'retcode',None)} {getattr(r,'comment',r)}")
    if tickets:
        st = load_state()
        st.append({"when": dt.datetime.now().isoformat(timespec="seconds"), "symbol": sym,
                   "side": side, "tickets": tickets, "entries": prices, "tps": tps[:3],
                   "sl": sl, "done": [False] * 3, "lots": LOTS})
        save_state(st)
        if notify:
            send_tg(f"🪜 {side} {sym} · 3 ไม้ @ {' / '.join(str(p) for p in prices)}\n"
                    f"TP {' / '.join(str(t) for t in tps[:3])} · SL {sl} · {LOTS} lot/ไม้")
    m.shutdown()
    return tickets


def modify_sl(m, ticket, new_sl, entry_hint=None):
    orders = m.orders_get(ticket=ticket)
    if orders:
        o = orders[0]
        req = {"action": m.TRADE_ACTION_MODIFY, "order": ticket, "symbol": o.symbol,
               "volume": o.volume_current, "type": o.type, "price": o.price_open,
               "sl": new_sl, "tp": getattr(o, "tp", None), "type_time": getattr(o, "type_time", 0),
               "expiration": getattr(o, "expiration", 0), "magic": getattr(o, "magic", 0), "deviation": 20}
        r = m.order_send(req)
        return (r is not None and r.retcode == m.TRADE_RETCODE_DONE), getattr(r, "comment", "")
    poss = m.positions_get(symbol="XAUUSD") or []
    for p in poss:
        if p.magic != MAGIC:
            continue
        if entry_hint is not None and abs(p.price_open - entry_hint) > 0.011:
            continue
        req = {"action": m.TRADE_ACTION_SLTP, "position": p.ticket,
               "sl": new_sl, "tp": p.tp}
        r = m.order_send(req)
        return (r is not None and r.retcode == m.TRADE_RETCODE_DONE), getattr(r, "comment", "")
    return False, "ไม่พอ order/position"


def watch():
    log(f"เริ่ม ladder watch poll={POLL}s")
    while True:
        try:
            m = init()
            if m is not None:
                st = load_state()
                changed = False
                for ladder in st:
                    for i, t in enumerate(ladder["tickets"]):
                        if ladder["done"][i]:
                            continue
                        deals = m.history_deals_get(order=t) or []
                        hit = any((getattr(d, "entry", None) == m.DEAL_ENTRY_OUT and d.profit > 0)
                                  or d.profit > 0 for d in deals)
                        if not hit:
                            continue
                        ladder["done"][i] = True
                        changed = True
                        log(f"TP{i+1} ถูก ticket {t} — เลื่อน SL ไม้ที่เหลือมาจุดทุน")
                        for j, other in enumerate(ladder["tickets"]):
                            if j == i or ladder["done"][j]:
                                continue
                            be = ladder["entries"][j] + (BE_OFFSET if ladder["side"] == "SELL" else -BE_OFFSET)
                            ok, msg = modify_sl(m, other, be, ladder["entries"][j])
                            log(f"  ไม้{j+1} ticket {other} SL -> {be} ok={ok} {msg}")
                        send_tg(f"🪜 TP{i+1} ถูกแล้ว · เลื่อน SL ไม้ที่เหลือมาจุดทุน ({BE_OFFSET} เหนือ/ใต้ entry)")
                if changed:
                    save_state(st)
                m.shutdown()
        except Exception as e:
            log("watch err " + str(e)[:200])
        time.sleep(POLL)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "watch":
        watch()
    elif cmd == "place":
        import line_signal_bot as bot
        sig = bot.parse_signal(" ".join(sys.argv[2:]))[0]
        print("tickets", place(sig))
    elif cmd == "status":
        print(json.dumps(load_state(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)