# LINE Trade Bridge — Complete System

ระบบอ่านสัญญาณจาก LINE Group "DuangTrader ดวงนักเทรด" ผ่าน Android Notification Listener → Cloudflare Worker Relay → Local Trading Engine → MT5 (HFM)

## 🏗️ Architecture

```
┌─────────────┐     HTTPS POST      ┌──────────────────┐     HTTPS Long-poll     ┌─────────────┐
│ LINE Group  │ ──────────────────▶ │ Cloudflare       │ ◀────────────────────── │  PC (Windows)│
│ "DuangTrader"│  (HMAC signed)     │ Worker Relay     │  (HMAC signed)          │  trading-tool│
└─────────────┘                     │ (D1 SQLite)      │                         └─────────────┘
       ▲                            └──────────────────┘                                    │
       │ LINE Push Notification                                                │
       │                                                                       ▼
       │                                  ┌─────────────────────────────────────────────┐
       │                                  │  Local Pipeline                             │
       │                                  │  fast_watch.py → line_desk.py → MT5 Bridge  │
       │                                  │  • Shorthand parser (57-60, S, 3)         │
       │                                  │  • PA proximity limit entry               │
       │                                  │  • Pre-trade cost card (Telegram)         │
       │                                  │  • 3-leg Ladder (3 TP per leg, BE trail)  │
       │                                  │  • signal_intel + meta_label filter       │
       │                                  └─────────────────────────────────────────────┘
       │
       ▼
┌─────────────┐
│ Android     │
│ Phone       │
│ (Notification│
│  Listener)  │
└─────────────┘
```

## 📁 Project Structure

```
line-bridge/
├── cloudflare-worker/          # Cloudflare Worker (Relay Server)
│   ├── worker.js              # Main worker code
│   ├── wrangler.toml          # Wrangler config
│   └── schema.sql             # D1 database schema
├── android-apk/               # Android App
│   ├── source/                # Kotlin source code
│   │   ├── app/
│   │   │   ├── src/main/
│   │   │   │   ├── java/com/x4n3z/linebridge/
│   │   │   │   │   ├── LineNotifListener.kt   # Notification listener service
│   │   │   │   │   ├── ConfigActivity.kt      # Config UI
│   │   │   │   │   ├── BootReceiver.kt        # Auto-start on boot
│   │   │   │   │   └── BridgeApp.kt           # Application class
│   │   │   │   ├── res/
│   │   │   │   │   ├── layout/activity_config.xml
│   │   │   │   │   └── values/
│   │   │   │   └── AndroidManifest.xml
│   │   │   ├── build.gradle.kts
│   │   │   └── ...
│   │   ├── build.gradle.kts (root)
│   │   ├── settings.gradle.kts
│   │   └── gradle.properties
│   ├── install_guide.md       # Installation guide with QR code
│   └── line-bridge.apk        # Built APK (after build)
├── pc-receiver/               # PC Side Receiver
│   ├── line_notif_receiver.py # Polls Cloudflare Worker
│   ├── fast_watch_patched.py  # Combined inotify + poller
│   └── config_patch.yaml      # Config additions
└── trading-core/              # Core Trading Logic
    ├── line_signal_bot_patched.py  # Parser + validator + executor
    └── ladder_manager.py           # 3-leg ladder manager
```

## 🚀 Quick Start

### 1. Deploy Cloudflare Worker

```bash
cd line-bridge/cloudflare-worker

# Install Wrangler
npm install -g wrangler

# Login
wrangler login

# Create D1 database
wrangler d1 create line-trade-relay-db
# Copy database_id → update wrangler.toml

# Run schema
wrangler d1 execute line-trade-relay-db --file=schema.sql

# Set HMAC secret (generate 32-byte hex)
wrangler secret put HMAC_KEY
# Enter: your-32-byte-hex-key

# Deploy
wrangler deploy
```

**Worker URL**: `https://line-trade-relay.<your-subdomain>.workers.dev`

### 2. Build Android APK

```bash
cd line-bridge/android-apk/source

# Open in Android Studio OR build with Gradle
./gradlew assembleRelease

# Output: app/build/outputs/apk/release/app-release.apk
# Copy to ../line-bridge.apk
```

### 3. Install & Configure Android App

1. Transfer `line-bridge.apk` to phone → Install
2. Grant permissions:
   - **Settings → Apps → Special Access → Notification Access** → Enable "LINE Trade Bridge"
   - **Settings → Battery → App Info → LINE Trade Bridge** → Unrestricted
3. Open app → Configure:
   - **Relay URL**: `https://line-trade-relay.<your-subdomain>.workers.dev`
   - **HMAC Key**: (same 32-byte hex from step 1)
   - **Group Filter**: `DuangTrader`
4. Tap **Test Connection** → Should show "เชื่อมต่อสำเร็จ ✅"
5. Tap **Save**

### 4. Setup PC Trading Tool

```bash
# Copy PC receiver files
cp line-bridge/pc-receiver/line_notif_receiver.py trading-tool/
cp line-bridge/pc-receiver/fast_watch_patched.py trading-tool/

# Append config
cat line-bridge/pc-receiver/config_patch.yaml >> trading-tool/config.yaml
# Edit config.yaml: replace <your-subdomain> and HMAC key

# Replace core trading files
cp line-bridge/trading-core/line_signal_bot_patched.py trading-tool/line_signal_bot.py
cp line-bridge/trading-core/ladder_manager.py trading-tool/ladder_manager.py
```

### 5. Run

```bash
cd trading-tool

# Test parser
python line_signal_bot.py selftest

# Run full pipeline (background)
python fast_watch_patched.py

# Or run as Windows service (VBS)
wscript run_silent_fast.vbs
```

## 📱 Signal Formats Supported

### Full Format
```
SELL GOLD XAUUSD
Entry 3754-3757
SL 3760
TP 3750
TP 3745
TP 3740
```

### Shorthand (Context-Aware)
```
57-60          → Entry zone 3757-3760 (from context ~3750)
S              → SELL
B              → BUY
3              → TP3 reference (last signal had 3 TPs)
```

### Thai Format
```
ขาย ทอง
เข้า 3754-3757
หยุด 3760
เป้า 3750
เป้า 3745
```

## ⚙️ Key Features

| Feature | Description |
|---------|-------------|
| **Android Notification Bridge** | No UIA, no LINE OA, works on personal phone |
| **Cloudflare Worker Relay** | Free, global edge, D1 SQLite, long-poll |
| **HMAC Authentication** | Secure phone→relay and PC→relay |
| **Shorthand Parser** | Handles `57-60`, `S`, `3` with context |
| **PA Proximity Limit** | Limit orders at zone edge (configurable ticks) |
| **Optional PA Confirm** | Wait for M1 close rejection before market entry |
| **Pre-Trade Cost Card** | Telegram inline keyboard with risk calc |
| **3-Leg Ladder** | 3 pending orders × 3 TP each, BE trail per leg |
| **Signal Intelligence** | Order flow + momentum + regime filter |
| **Meta-Label P(win)** | ML-based win probability filter |
| **SQLite Persistence** | Signals, seen keys, ladder state |

## 🔧 Configuration (config.yaml)

```yaml
# LINE Notification Bridge
notif_bridge_enabled: true
notif_relay_url: "https://line-trade-relay.xxx.workers.dev"
notif_hmac_key: "your-32-byte-hex-key"
notif_poll_interval: 30000
notif_group_filter: "DuangTrader"

# PA Entry
PA_CONFIRM: 0              # 0=proximity limit, 1=wait PA confirm
PA_TF: "M1"
PA_MAX_BARS: 12
PA_PROXIMITY_TICKS: 0.5

# Ladder
line_ladder: 3
LINE_LADDER_LOTS: 0.01
LINE_LADDER_BE_OFFSET: 0.10
LINE_LADDER_POLL: 3

# TP Mode
line_tp_mode: last         # Use furthest TP (TP3)

# Risk (from line_desk.py)
line_risk_pct: 5.0
line_max_risk_pct: 10.0
line_max_lots: 0.10
line_dry_run: 0
line_min_lot_fallback: 1
line_max_trades_day: 6
line_max_age_min: 20
line_symbols: XAUUSD,XAGUSD
```

## 📊 Monitoring

- **Worker Health**: `https://xxx.workers.dev/health`
- **Worker Stats**: `https://xxx.workers.dev/stats`
- **Cloudflare Dashboard**: Workers → Logs
- **Local Logs**: `fast_watch.log`, `line_desk.log`, `ladder.log`

## 🛠️ Development

### Run Selftest
```bash
python line_signal_bot.py selftest
```

### Parse Only
```bash
python line_signal_bot.py parse signals.txt
```

### Dry-run Execute
```bash
python line_signal_bot.py exec signals.txt
```

### Ladder Manager
```bash
python ladder_manager.py place "SELL XAUUSD Entry 3754-3757 SL 3760 TP 3750 TP2 3745 TP3 3740"
python ladder_manager.py watch
python ladder_manager.py status
```

## 🔐 Security

- HMAC-SHA256 on all relay communications
- 32-byte hex key (rotate quarterly)
- Worker only accepts signed requests
- Phone only sends to configured relay URL
- PC only polls with valid signature

## 📝 License

MIT License — Use at your own risk.

## ⚠️ Disclaimer

**ไม่ใช่คำแนะนำทางการเงิน — ทดสอบก่อนใช้เงินจริง**

ระบบนี้เป็นเครื่องมืออัตโนมัติสำหรับการเทรดส่วนตัว ใช้งานด้วยความรับผิดชอบของตัวเอง