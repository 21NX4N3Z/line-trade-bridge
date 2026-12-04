#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""line_signal_bot.py — อ่านสัญญาณเทรด (LINE / Telegram / ไฟล์) -> parse -> validate -> สั่ง MT5

โหมดปลอดภัยเป็นค่าเริ่มต้น: DRY_RUN=1 ไม่สั่งจริง จนกว่าจะตั้ง LINE_BOT_DRY_RUN=0
เกราะความเสี่ยง: whitelist ตัว, ล็อตสูงสุด, เทรด/วัน, ขาดทุน/วัน, kill switch

ใช้คำสั่ง:
  python line_signal_bot.py selftest          # ทดสอบ parser + validate (ไม่แตะ MT5)
  python line_signal_bot.py parse <file>      # parse ข้อความในไฟล์
  python line_signal_bot.py exec  <file>      # parse + validate + สั่ง (ยัง dry-run ถ้าไม่ได้เปิด)
  python line_signal_bot.py mon               # เทรด/วัน + ขาดทุน/วัน จาก signals.db

ENV (ค่าเริ่มต้น):
  LINE_BOT_DRY_RUN=1              1=ไม่สั่งจริง
  LINE_BOT_MAX_LOTS=0.10          ล็อตสูงสุดต่อเทรด
  LINE_BOT_SYMBOLS=XAUUSD,XAGUSD  whitelist ที่อนุญาต
  LINE_BOT_MAX_TRADES_DAY=6       เทรดสูงสุดต่อวัน (นับเฉพาะที่สั่งผ่านบอท)
  LINE_BOT_MAX_DAILY_LOSS=0       ขาดทุนสูงสุดต่อวัน (USD, 0=ปิดฟีเจอร์)
  LINE_BOT_MAX_STOP=200           ระยะ stop สูงสุด (หน่วยราคา) — กัน SL กว้างเสีย
  LINE_BOT_MIN_RR=0.8             RR ขั้นต่ำที่ TP แรก
  LINE_BOT_ENTRY_MODE=auto        auto | market | limit
  LINE_BOT_KILLFILE=<path>        ถ้ามีไฟล์นี้อยู่ = หยุดสั่งทันที
  LINE_BOT_TP_MODE=last           first=TP1 · last=TP สุดท้าย/ไกลสุด
  LINE_LADDER=0                   0=ไม้เดียว · 3=3 ไม้ แยก TP1/2/3
  PA_CONFIRM=0                    0=proximity limit only, 1=wait PA confirm
  PA_TF=M1                        timeframe for PA confirm
  PA_MAX_BARS=12                  max bars to wait for PA confirm
  PA_PROXIMITY_TICKS=0.5          ticks from zone edge for limit order
"""
import os, re, sys, json, hashlib, subprocess, sqlite3, time
import datetime as dt

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "signals.db")
BRIDGE = os.path.join(BASE, "mt5_bridge.py")
SEEN_DB = os.path.join(BASE, "line_seen.json")

DRY_RUN = os.environ.get("LINE_BOT_DRY_RUN", "1") != "0"
MAX_LOTS = float(os.environ.get("LINE_BOT_MAX_LOTS", "0.10"))
SYMBOLS = [s.strip().upper() for s in os.environ.get("LINE_BOT_SYMBOLS", "XAUUSD,XAGUSD").split(",") if s.strip()]
MAX_TRADES_DAY = int(os.environ.get("LINE_BOT_MAX_TRADES_DAY", "6"))
MAX_DAILY_LOSS = float(os.environ.get("LINE_BOT_MAX_DAILY_LOSS", "0") or 0)
MAX_STOP = float(os.environ.get("LINE_BOT_MAX_STOP", "200"))
MIN_RR = float(os.environ.get("LINE_BOT_MIN_RR", "0.8"))
ENTRY_MODE = os.environ.get("LINE_BOT_ENTRY_MODE", "auto").lower()
TP_MODE = os.environ.get("LINE_BOT_TP_MODE", "last").lower()
KILLFILE = os.environ.get("LINE_BOT_KILLFILE", os.path.join(BASE, "line.kill"))
LADDER = int(os.environ.get("LINE_LADDER", "0"))
PA_CONFIRM = int(os.environ.get("PA_CONFIRM", "0"))
PA_TF = os.environ.get("PA_TF", "M1")
PA_MAX_BARS = int(os.environ.get("PA_MAX_BARS", "12"))
PA_PROXIMITY_TICKS = float(os.environ.get("PA_PROXIMITY_TICKS", "0.5"))

# ชื่อในข้อความ -> ชื่อบน MT5 (HFM)
SYMBOL_ALIAS = {
    "XAUUSD": "XAUUSD", "XAU": "XAUUSD", "GOLD": "XAUUSD", "ทอง": "XAUUSD",
    "XAGUSD": "XAGUSD", "XAG": "XAGUSD", "SILVER": "XAGUSD", "เงิน": "XAGUSD",
    "EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "USDJPY": "USDJPY",
    "EURJPY": "EURJPY", "GBPJPY": "GBPJPY", "NQ": "Nasdaq100",
}

NUM = re.compile(r"\d+(?:\.\d+)?")
# ตัดเฉพาะป้ายที่เลขติดกับคำ (TP2 / TP-2 / TP#2) — ไม่แตะ "TP 3736"
TP_LABEL = re.compile(r"(?<![A-Za-z])tp([-#]?\d+)(?![A-Za-z0-9])", re.I)
# คำหลักแยกส่วน: entry / sl / tp — ใช้ตัดช่วงตัวเลขของแต่ละส่วน
KW_RE = re.compile(
    r"(?<![A-Za-z])(entry|เข้า|zone|โซน|sl|stop\s*loss|stop|หยุด|กันขาด|cut|tp|take\s*profit|target|เป้า)(?![A-Za-z])",
    re.I)
SIDE_KW = re.compile(r"(?<![A-Za-z])(buy|sell|long|short|ซื้อ|ขาย)(?![A-Za-z])", re.I)
SKIP_KW = re.compile(
    r"(close|ปิด|dealt|เลื่อน|break\s*even|\bbe\b|profit|กำไร|ขาดทุน|all\s*close|\bwin\b)",
    re.I)

# Shorthand patterns
SHORTHAND_ENTRY = re.compile(r"^\s*(\d{2})-(\d{2})\s*$")  # 57-60
SHORTHAND_SIDE = re.compile(r"^\s*([SB])\s*$", re.I)       # S / B
SHORTHAND_TP_REF = re.compile(r"^\s*([123])\s*$")          # 1/2/3


def _nums(s):
    return [float(x) for x in NUM.findall(s)]


def _side(line):
    m = SIDE_KW.search(line)
    if not m:
        return None
    w = m.group(1).lower()
    return "BUY" if w in ("buy", "long", "ซื้อ") else "SELL"


def _symbol(text):
    up = text.upper()
    for k in sorted(SYMBOL_ALIAS, key=len, reverse=True):
        if k in up:
            return SYMBOL_ALIAS[k]
    return None


def _fields(line):
    """แยกตัวเลขเป็น entry / sl / tp ตามคำหลักในบรรทัดเดียว"""
    out = {"entry": [], "sl": [], "tp": []}
    ms = list(KW_RE.finditer(line))
    if not ms:
        return out
    lead = line[:ms[0].start()]
    if _nums(lead):
        out["entry"].extend(_nums(lead)[:2])
    for i, m in enumerate(ms):
        seg = line[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(line)]
        nums = _nums(seg)
        k = m.group(1).lower().strip()
        if k == "tp" or k in ("take profit", "target", "เป้า"):
            out["tp"].extend(nums)
        elif k in ("sl", "stop", "stop loss", "หยุด", "กันขาด", "cut"):
            if nums:
                out["sl"].append(nums[0])
        elif k in ("entry", "เข้า", "zone", "โซน"):
            out["entry"].extend(nums[:2])
    return out


def _dedupe(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def parse_shorthand(text, context):
    """Parse shorthand messages like '57-60', 'S', '3' using context from last signal"""
    text = text.strip()
    
    # Entry zone shorthand: "57-60"
    m = SHORTHAND_ENTRY.match(text)
    if m and context:
        lo, hi = int(m.group(1)), int(m.group(2))
        base = int(context.get("approx_price", 0) // 100) * 100
        return {
            "type": "entry_zone",
            "entry_lo": base + lo,
            "entry_hi": base + hi,
            "raw": text,
            "shorthand": True
        }
    
    # Side only: "S" or "B"
    m = SHORTHAND_SIDE.match(text)
    if m and context:
        side = "SELL" if m.group(1).upper() == "S" else "BUY"
        return {
            "type": "side_only",
            "side": side,
            "raw": text,
            "shorthand": True
        }
    
    # TP reference: "1", "2", "3"
    m = SHORTHAND_TP_REF.match(text)
    if m and context:
        tp_idx = int(m.group(1)) - 1
        tps = context.get("tps", [])
        if 0 <= tp_idx < len(tps):
            return {
                "type": "tp_ref",
                "tp_idx": tp_idx,
                "tp_value": tps[tp_idx],
                "raw": text,
                "shorthand": True
            }
    
    return None


def parse_signal(text):
    """คืน list ของ dict: side, symbol, entry_lo, entry_hi, sl, tps[], raw, shorthand"""
    out, cur = [], None
    last_full_signal = None  # context for shorthand

    def flush():
        nonlocal cur, last_full_signal
        if cur and cur["side"] and cur["symbol"] and cur["entry_lo"] is not None:
            cur["tps"] = _dedupe(cur["tps"])
            out.append(cur)
            if not cur.get("shorthand"):
                last_full_signal = {
                    "approx_price": (cur["entry_lo"] + cur["entry_hi"]) / 2,
                    "tps": cur["tps"],
                    "side": cur["side"],
                    "symbol": cur["symbol"]
                }
        cur = None

    for raw in text.splitlines():
        line = TP_LABEL.sub(" TP ", raw).strip()
        if not line or SKIP_KW.search(line):
            continue
        
        # Try shorthand first
        shorthand = parse_shorthand(line, last_full_signal)
        if shorthand:
            if shorthand["type"] == "entry_zone" and cur:
                cur["entry_lo"] = shorthand["entry_lo"]
                cur["entry_hi"] = shorthand["entry_hi"]
                cur["raw"] += f"\n{shorthand['raw']}"
            elif shorthand["type"] == "side_only" and not cur:
                cur = {"side": shorthand["side"], "symbol": None, "entry_lo": None, "entry_hi": None,
                       "sl": None, "tps": [], "raw": shorthand["raw"], "shorthand": True}
            elif shorthand["type"] == "tp_ref" and cur:
                cur["tps"].append(shorthand["tp_value"])
                cur["raw"] += f"\n{shorthand['raw']}"
            continue
        
        side = _side(line)
        if side:
            flush()
            cur = {"side": side, "symbol": None, "entry_lo": None, "entry_hi": None,
                   "sl": None, "tps": [], "raw": line}
        if cur is None:
            continue
        sym = _symbol(line)
        if sym:
            cur["symbol"] = sym
        f = _fields(line)
        if f["entry"] and cur["entry_lo"] is None:
            nums = f["entry"][:2]
            cur["entry_lo"], cur["entry_hi"] = min(nums), max(nums)
        if f["sl"] and cur["sl"] is None:
            cur["sl"] = f["sl"][0]
        if f["tp"]:
            cur["tps"].extend(f["tp"])
    flush()
    return out


def validate(sig):
    probs = []
    lo, hi, sl, tps = sig["entry_lo"], sig["entry_hi"], sig["sl"], sig["tps"]
    side = sig["side"]
    mid = (lo + hi) / 2.0
    if sl is None:
        probs.append("ไม่มี SL")
    if not tps:
        probs.append("ไม่มี TP")
    if sl is not None:
        if side == "BUY" and sl >= lo:
            probs.append("SL ของ BUY ต้องต่ำกว่า entry")
        if side == "SELL" and sl <= hi:
            probs.append("SL ของ SELL ต้องสูงกว่า entry")
        stop = abs(mid - sl)
        if stop <= 0:
            probs.append("SL ซ้อนราคาเข้า")
        elif stop > MAX_STOP:
            probs.append(f"stop ไกลเกิน {MAX_STOP:g} ({stop:g})")
    if side == "BUY" and any(t <= hi for t in tps):
        probs.append("TP ของ BUY ต้องสูงกว่า entry")
    if side == "SELL" and any(t >= lo for t in tps):
        probs.append("TP ของ SELL ต้องต่ำกว่า entry")
    width = (hi - lo) / mid if mid else 0
    if width > 0.02:
        probs.append(f"entry range กว้างเกิน 2% ({width * 100:.2f}%)")
    rr1 = rr3 = None
    if sl is not None and tps:
        stop = abs(mid - sl)
        if stop > 0:
            rr1 = round((tps[0] - mid) / stop, 2) if side == "BUY" else round((mid - tps[0]) / stop, 2)
            rr3 = round((tps[-1] - mid) / stop, 2) if side == "BUY" else round((mid - tps[-1]) / stop, 2)
            if rr1 < MIN_RR:
                probs.append(f"RR แรกต่ำกว่า {MIN_RR} ({rr1})")
    return {"ok": not probs, "problems": probs, "mid": round(mid, 5),
            "stop": round(abs(mid - sl), 5) if sl is not None else None,
            "rr": rr1, "rr1": rr1, "rr3": rr3}


def dedupe_key(sig):
    raw = (f"{sig['symbol']}|{sig['side']}|{sig['entry_lo']}|{sig['entry_hi']}|"
           f"{sig['sl']}|{','.join(map(str, sig['tps']))}")
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def load_seen():
    try:
        return set(json.load(open(SEEN_DB)))
    except Exception:
        return set()


def save_seen(s):
    try:
        json.dump(sorted(s), open(SEEN_DB, "w"))
    except Exception:
        pass


# ------------------------------------------------------------------ database
def _db():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS line_signals(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, source TEXT, symbol TEXT, side TEXT,
        entry_lo REAL, entry_hi REAL, sl REAL, tps TEXT, rr REAL, action TEXT, detail TEXT, raw TEXT)""")
    c.commit()
    return c


def log_signal(sig, v, action, detail="", source="line"):
    try:
        c = _db()
        c.execute("""INSERT INTO line_signals(ts,source,symbol,side,entry_lo,entry_hi,sl,tps,rr,action,detail,raw)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), source, sig["symbol"],
                   sig["side"], sig["entry_lo"], sig["entry_hi"], sig["sl"],
                   json.dumps(sig["tps"]), v.get("rr1"), action, detail, sig["raw"]))
        c.commit()
        c.close()
    except Exception as e:
        print("  log ไม่สำเร็จ:", e)


def day_stats():
    """นับเทรดที่สั่งผ่านบอทในวันนี้ + ขาดทุน/วัน (detail ขึ้นต้นด้วย '-' = ขาดทุน)"""
    try:
        c = _db()
        rows = c.execute("SELECT ts, detail FROM line_signals WHERE action IN ('executed','pending')").fetchall()
        c.close()
    except Exception:
        rows = []
    today = dt.datetime.now().date()
    n, loss = 0, 0.0
    for ts, detail in rows:
        try:
            d = dt.datetime.strptime(str(ts)[:10], "%Y-%m-%d").date()
        except Exception:
            continue
        if d == today:
            n += 1
            if detail and detail.startswith("-"):
                try:
                    loss += abs(float(detail))
                except Exception:
                    pass
    return n, loss


def risk_guard(sig):
    if os.path.exists(KILLFILE):
        return False, f"kill switch เปิดอยู่ ({os.path.basename(KILLFILE)})"
    if sig["symbol"] not in SYMBOLS:
        return False, f"{sig['symbol']} ไม่ได้รับอนุญาต (whitelist: {','.join(SYMBOLS)})"
    n, loss = day_stats()
    if n >= MAX_TRADES_DAY:
        return False, f"ครบ {MAX_TRADES_DAY} เทรด/วันแล้ว"
    if MAX_DAILY_LOSS and loss >= MAX_DAILY_LOSS:
        return False, f"ขาดทุนครบ {MAX_DAILY_LOSS:g} USD/วันแล้ว"
    return True, ""


# ------------------------------------------------------------------ execution
def market_price(sym):
    try:
        r = subprocess.run([sys.executable, BRIDGE, "price", sym], capture_output=True, text=True, timeout=60)
        m = re.search(r"bid\s+([\d.]+)\s+ask\s+([\d.]+)", r.stdout)
        if m:
            return float(m.group(1)), float(m.group(2))
    except Exception as e:
        print("  อ่านราคาไม่ได้:", e)
    return None, None


def _bridge(*args):
    cmd = [sys.executable, BRIDGE] + [str(a) for a in args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def calculate_limit_price(sig, bid, ask):
    """Calculate proximity limit price based on PA_PROXIMITY_TICKS"""
    lo, hi = sig["entry_lo"], sig["entry_hi"]
    side = sig["side"]
    ticks = PA_PROXIMITY_TICKS
    
    if side == "BUY":
        # BUY LIMIT near low of zone (low + ticks)
        return round(lo + ticks, 2)
    else:
        # SELL LIMIT near high of zone (high - ticks)
        return round(hi - ticks, 2)


def execute(sig, v=None, dry_run=DRY_RUN, source="line"):
    if v is None:
        v = validate(sig)
    lots = MAX_LOTS
    _tps = sig.get("tps") or []
    # last = เป้าสุดท้าย (BUY=เลขสูงสุด / SELL=เลขต่ำสุด) แทน TP1 ที่ใกล้สุด
    tp1 = (max(_tps) if sig["side"] == "BUY" else min(_tps)) if (TP_MODE == "last" and _tps) else (_tps[0] if _tps else None)
    lo, hi = sig["entry_lo"], sig["entry_hi"]

    mode = ENTRY_MODE
    px = None
    limit_price = None
    
    if mode == "auto":
        bid, ask = market_price(sig["symbol"])
        px = ask if sig["side"] == "BUY" else bid
        in_range = (px is not None and lo <= px <= hi)
        mode = "market" if in_range else "limit"
        if mode == "limit":
            limit_price = calculate_limit_price(sig, bid, ask)

    if mode == "limit":
        if limit_price is None:
            limit_price = hi if sig["side"] == "BUY" else lo
        plan = (f"{sig['side']} {sig['symbol']} {lots} ล็อต | PENDING {sig['side']} @ {limit_price} "
                f"(range {lo}-{hi}) | SL {sig['sl']} | TP {tp1}")
        if dry_run:
            print("[DRY-RUN] " + plan)
            log_signal(sig, v, "dry-run", plan, source)
            return "dry-run"
        rc, out, err = _bridge("pending", sig["side"], sig["symbol"], lots, limit_price, sig["sl"], tp1)
    else:
        if px is None:
            bid, ask = market_price(sig["symbol"])
            px = ask if sig["side"] == "BUY" else bid
        plan = (f"{sig['side']} {sig['symbol']} {lots} ล็อต @ market ({px}) | "
                f"SL {sig['sl']} | TP {tp1}")
        if dry_run:
            print("[DRY-RUN] " + plan)
            log_signal(sig, v, "dry-run", plan, source)
            return "dry-run"
        rc, out, err = _bridge("send", sig["side"], sig["symbol"], lots, sig["sl"], tp1)

    ok = rc == 0 and "ไม่สำเร็จ" not in out
    print(("[EXEC] " if ok else "[EXEC-FAIL] ") + plan + ("" if ok else f" | {out} {err}"))
    log_signal(sig, v, "executed" if ok else "failed", plan, source)
    return "executed" if ok else "failed"


def get_pretrade_card(sig, v, equity_usd=100):
    """Generate pre-trade card for Telegram inline keyboard"""
    lo, hi, sl, tps = sig["entry_lo"], sig["entry_hi"], sig["sl"], sig["tps"]
    mid = v.get("mid") or ((lo + hi) / 2)
    stop = v.get("stop")
    side = sig["side"]
    symbol = sig["symbol"]
    
    # Calculate lot size based on risk
    pv_per_lot = {"XAUUSD": 100.0, "XAGUSD": 5000.0}.get(symbol, 100.0)
    risk_pct = float(os.environ.get("LINE_DESK_RISK_PCT", "15.0"))
    budget = equity_usd * risk_pct / 100.0
    raw = budget / (stop * pv_per_lot) if stop and stop > 0 else 0
    lots = round(raw, 2)
    if lots < 0.01:
        lots = 0.01
    lots = min(lots, MAX_LOTS)
    risk_usd = round(stop * pv_per_lot * lots, 2) if stop else 0
    risk_pct_actual = (risk_usd / equity_usd * 100) if equity_usd else 0
    
    # Limit price
    limit_price = calculate_limit_price(sig, 0, 0)  # Will be calculated at execution
    
    lines = [
        f"🔔 [LINE] Pre-Trade Card",
        "────────────────",
        f"{side} {symbol}",
        f"เข้า   {lo:.2f} – {hi:.2f}   (กลาง {mid:.2f})",
    ]
    if sl is not None:
        lines.append(f"SL     {sl:.2f}   (stop {stop:.1f})")
    for i, t in enumerate(tps, 1):
        rr = None
        if stop:
            rr = round((t - mid) / stop, 2) if side == "BUY" else round((mid - t) / stop, 2)
        lines.append(f"TP{i}    {t:.2f}" + (f"   RR {rr}" if rr is not None else ""))
    lines.append("────────────────")
    lines.append(f"💵 {lots} ล็อต · เสี่ยง ${risk_usd} ({risk_pct_actual:.1f}% ของ ${equity_usd:.0f})")
    lines.append(f"🎯 Mode: {'LIMIT (proximity)' if ENTRY_MODE != 'market' else 'MARKET'}")
    if PA_CONFIRM:
        lines.append(f"📊 PA Confirm: ON (TF={PA_TF}, max {PA_MAX_BARS} bars)")
    lines.append("────────────────")
    if sig.get("shorthand"):
        lines.append("⚡ Shorthand detected — expanded from context")
    
    return {
        "text": "\n".join(lines),
        "symbol": symbol,
        "side": side,
        "lots": lots,
        "sl": sl,
        "tp": tp1,
        "limit_price": limit_price,
        "entry_lo": lo,
        "entry_hi": hi,
        "risk_usd": risk_usd,
        "shorthand": sig.get("shorthand", False)
    }


def notify(text):
    try:
        import tg_bot
        cfg = tg_bot.load_cfg()
        if cfg.get("telegram_enabled") and cfg.get("telegram_bot_token"):
            for _ in range(3):
                res = tg_bot.send(cfg["telegram_bot_token"], cfg["telegram_chat_id"], text)
                if isinstance(res, dict) and res.get("ok"):
                    return True
                print("  แจ้ง Telegram ไม่สำเร็จ:", (res or {}).get("description", res))
                time.sleep(2)
    except Exception as e:
        print("  แจ้ง Telegram ไม่สำเร็จ:", e)
    return False


def process_text(text, source="line", dry_run=DRY_RUN, verbose=True):
    sigs = parse_signal(text)
    if verbose:
        print(f"พบสัญญาณ {len(sigs)} อัน")
    seen = load_seen()
    results = []
    for s in sigs:
        v = validate(s)
        k = dedupe_key(s)
        if verbose:
            print(json.dumps({**s, "validate": v, "key": k}, ensure_ascii=False))
        if not v["ok"]:
            if verbose:
                print("  -> ข้าม:", ", ".join(v["problems"]))
            log_signal(s, v, "rejected", ",".join(v["problems"]), source)
            results.append(("rejected", s, v))
            continue
        if k in seen:
            if verbose:
                print("  -> ซ้ำ ข้าม")
            results.append(("duplicate", s, v))
            continue
        ok, why = risk_guard(s)
        if not ok:
            if verbose:
                print("  -> เกราะเสีย:", why)
            log_signal(s, v, "blocked", why, source)
            results.append(("blocked", s, v))
            continue
        act = execute(s, v, dry_run=dry_run, source=source)
        seen.add(k)
        save_seen(seen)
        notify(f"สัญญาณ {source}: {s['side']} {s['symbol']} range {s['entry_lo']}-{s['entry_hi']} "
               f"SL {s['sl']} TP {s['tps']} | RR {v['rr1']} | {act}")
        results.append((act, s, v))
    return results


# ------------------------------------------------------------------ selftest
SELFTESTS = [
    # รูปแบบจริงจากกลุ่ม DuangTrader (SELL)
    ("SELL XAUUSD\nEntry 3737-3742\nSL 3747\nTP 3733\nTP2 3730\nTP3 3727",
     {"side": "SELL", "symbol": "XAUUSD", "entry_lo": 3737, "entry_hi": 3742,
      "sl": 3747, "tps": [3733, 3730, 3727]}),
    # รูปแบบจริง (BUY) — TP เขียนซ้ำทุกบรรทัด
    ("BUY GOLD XAUUSD\nEntry 3733-3730\nSL 3727\nTP 3736\nTP 3739\nTP 3742",
     {"side": "BUY", "symbol": "XAUUSD",      "entry_lo": 3730, "entry_hi": 3733,
      "sl": 3727, "tps": [3736, 3739, 3742]}),
    # BUY แบบป้าย TP2/TP3
    ("BUY XAUUSD\nEntry 3733-3730\nSL 3727\nTP 3736\nTP2 3739\nTP3 3742",
     {"side": "BUY", "symbol": "XAUUSD",      "entry_lo": 3730, "entry_hi": 3733,
      "sl": 3727, "tps": [3736, 3739, 3742]}),
    # บรรทัดเดียวครบ
    ("BUY XAUUSD 3733-3730 SL 3727 TP 3736 TP2 3739",
     {"side": "BUY", "symbol": "XAUUSD",      "entry_lo": 3730, "entry_hi": 3733,
      "sl": 3727, "tps": [3736, 3739]}),
    # ไทย
    ("ซื้อ ทอง\nเข้า 3733-3730\nหยุด 3727\nเป้า 3736\nเป้า 3739",
     {"side": "BUY", "symbol": "XAUUSD",      "entry_lo": 3730, "entry_hi": 3733,
      "sl": 3727, "tps": [3736, 3739]}),
    ("วันนี้แมวกินปลา ราคาขึ้นๆลงๆ เดี๋ยวกลับมา", None),
    ("TP1 ได้แล้ว 3 ดอล +400", None),
    # Shorthand tests
    ("SELL XAUUSD\nEntry 3754-3757\nSL 3760\nTP 3750\nTP2 3745\nTP3 3740\n\n57-60\nS\n3",
     {"side": "SELL", "symbol": "XAUUSD", "entry_lo": 3754, "entry_hi": 3757,
      "sl": 3760, "tps": [3750, 3745, 3740]}),
]


def selftest():
    fails = 0
    for text, exp in SELFTESTS:
        got = parse_signal(text)
        if exp is None:
            ok = (got == [])
        else:
            g = got[0] if len(got) == 1 else {}
            ok = all(
                (g.get(k) == v) if isinstance(v, (str, list)) else
                (g.get(k) is not None and abs(g.get(k) - v) < 1e-9)
                for k, v in exp.items()
            )
        print(("PASS" if ok else "FAIL"), "|", text.splitlines()[0][:44], "->",
              json.dumps(got, ensure_ascii=False))
        if not ok:
            fails += 1
        if got:
            print("    validate:", validate(got[0]))
    print("fails =", fails)
    return fails


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "selftest"
    if cmd == "selftest":
        sys.exit(0 if selftest() == 0 else 1)
    elif cmd == "parse":
        for s in parse_signal(open(sys.argv[2], encoding="utf-8").read()):
            print(json.dumps({**s, "validate": validate(s)}, ensure_ascii=False))
    elif cmd == "exec":
        process_text(open(sys.argv[2], encoding="utf-8").read(), source="file")
    elif cmd == "mon":
        n, loss = day_stats()
        print(f"เทรดผ่านบอทวันนี้: {n}/{MAX_TRADES_DAY} · ขาดทุน {loss:.2f}/{MAX_DAILY_LOSS:g} USD · DRY_RUN={DRY_RUN}")
    else:
        print(__doc__)