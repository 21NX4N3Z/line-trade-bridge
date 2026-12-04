# line-bridge/pc-receiver/line_notif_receiver.py
# รันใน fast_watch.py process (ไม่ต้องแยก process)
import os, hmac, hashlib, time, json, asyncio
from pathlib import Path
import httpx

BASE = Path(__file__).parent.parent
CONFIG = BASE / "config.yaml"

def load_cfg():
    cfg = {}
    for ln in open(CONFIG, encoding="utf-8"):
        ln = ln.split("#")[0].strip()
        if ":" in ln:
            k, v = ln.split(":", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg

CFG = load_cfg()
RELAY_URL = CFG.get("notif_relay_url", "").rstrip("/")
HMAC_KEY = CFG.get("notif_hmac_key", "")
POLL_WAIT = int(CFG.get("notif_poll_interval", "30000"))
GROUP_FILTER = CFG.get("notif_group_filter", "DuangTrader")
INBOX = BASE / "line_inbox.jsonl"
CURSOR_FILE = BASE / "line_notif_cursor.txt"

def sign(data: bytes) -> str:
    return hmac.new(HMAC_KEY.encode(), data, hashlib.sha256).hexdigest()

def load_cursor() -> str:
    try:
        return open(CURSOR_FILE).read().strip()
    except Exception:
        return "0"

def save_cursor(ts: str):
    try:
        open(CURSOR_FILE, "w").write(ts)
    except Exception:
        pass

def append_inbox(msg: dict):
    # Schema compatible with existing line_inbox.jsonl
    record = {
        "sender": msg.get("sender", ""),
        "text": msg.get("text", ""),
        "time": msg.get("ts", "")[11:16],  # HH:MM
        "date": msg.get("ts", "")[:10],
        "ts": msg.get("ts", ""),
    }
    with open(INBOX, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

async def poll_relay():
    since = load_cursor()
    print(f"[notif] Starting poll from ts={since} -> {RELAY_URL}")

    async with httpx.AsyncClient(timeout=POLL_WAIT/1000 + 10) as client:
        while True:
            try:
                params = {"since": since, "wait": POLL_WAIT, "limit": 100}
                headers = {"X-Signature": sign(f"poll:{since}:{POLL_WAIT}".encode())}
                r = await client.get(f"{RELAY_URL}/poll", params=params, headers=headers)

                if r.status_code == 204:  # No new messages
                    continue
                if r.status_code != 200:
                    print(f"[notif] Relay error {r.status_code}: {r.text[:200]}")
                    await asyncio.sleep(5)
                    continue

                messages = r.json()
                if not isinstance(messages, list):
                    continue

                for msg in messages:
                    # Filter group (defense in depth)
                    if GROUP_FILTER and GROUP_FILTER.lower() not in (msg.get("group","").lower()):
                        continue
                    append_inbox(msg)
                    since = msg.get("ts", since)
                    print(f"[notif] Ingested: {msg.get('sender')} - {msg.get('text')[:60]}")

                save_cursor(since)

            except httpx.TimeoutException:
                continue  # Long-poll timeout is normal
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[notif] Poll error: {e}")
                await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(poll_relay())