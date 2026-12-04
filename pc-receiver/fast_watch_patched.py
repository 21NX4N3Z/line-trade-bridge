# line-bridge/pc-receiver/fast_watch_patched.py
# แทนที่ fast_watch.py เดิม — รวม notif poller + inotify watcher
import os, sys, time, subprocess, asyncio, threading
from pathlib import Path

BASE = Path(__file__).parent.parent
INBOX = BASE / "line_inbox.jsonl"
LOG = BASE / "fast_watch.log"
LOCK = BASE / "fast_watch.lock"
POLL = float(os.environ.get("FAST_WATCH_POLL", "2"))

# Import notif poller
sys.path.insert(0, str(BASE))
from line_notif_receiver import poll_relay

def log(m):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {m}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def stamp():
    try:
        st = os.stat(INBOX)
        return (st.st_size, st.st_mtime_ns)
    except Exception:
        return None

def run_desk():
    env = os.environ.copy()
    log("inbox changed -> run line_desk.py")
    try:
        r = subprocess.run([sys.executable, str(BASE / "line_desk.py")],
                           cwd=BASE, env=env, capture_output=True, text=True, timeout=240)
        for ln in ((r.stdout or "") + "\n" + (r.stderr or "")).splitlines():
            if ln.strip():
                log("desk: " + ln.strip()[:300])
    except Exception as e:
        log(f"desk error: {e}")

def inotify_loop():
    last = stamp()
    while True:
        try:
            cur = stamp()
            if cur is not None and cur != last:
                last = cur
                try:
                    fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.close(fd)
                except FileExistsError:
                    log("desk running, skip")
                    time.sleep(POLL)
                    continue
                try:
                    run_desk()
                finally:
                    try:
                        os.unlink(LOCK)
                    except Exception:
                        pass
        except Exception as e:
            log(f"inotify err: {e}")
        time.sleep(POLL)

async def main():
    log("fast_watch starting: inotify + notif_poller")
    # Start notif poller in background thread
    notif_task = asyncio.create_task(poll_relay())
    # Run inotify in thread
    inotify_thread = threading.Thread(target=inotify_loop, daemon=True)
    inotify_thread.start()
    try:
        await notif_task
    except KeyboardInterrupt:
        log("shutdown")
        notif_task.cancel()

if __name__ == "__main__":
    asyncio.run(main())