# LINE Trade Bridge — Installation Guide

## 📱 Download APK
[![LINE Trade Bridge APK](https://api.qrserver.com/v1/create-qr-code/?size=200x200&data=https%3A%2F%2Fgithub.com%2F21NX4N3Z%2Fline-trade-bridge%2Freleases%2Fdownload%2Fv1.0%2Fline-bridge.apk)](https://github.com/21NX4N3Z/line-trade-bridge/releases/download/v1.0/line-bridge.apk)

**Direct Link**: https://github.com/21NX4N3Z/line-trade-bridge/releases/download/v1.0/line-bridge.apk

---

## 🛠️ Setup Steps (5 นาที)

### 1. Install APK
- เปิดลิงก์บนโทรศัพท์ → ดาวน์โหลด `line-bridge.apk` → ติดตั้ง (Allow from this source)

### 2. Grant Notification Access
```
Settings → Apps → Special App Access → Notification Access
→ หา "LINE Trade Bridge" → เปิด On
```
⚠️ **สำคัญ**: ต้องเปิดให้ทั้ง "Allow notification access" และ "Allow access to notification content"

### 3. Battery Optimization — Unrestricted
```
Settings → Battery → App Info → LINE Trade Bridge
→ Battery Usage → Unrestricted (หรือ "ไม่จำกัด")
```
⚠️ ไม่ทำข้อนี้ service จะถูก kill พอหน้าจอปิด

### 4. Open App & Configure
เปิดแอป **"LINE Trade Bridge"** จากลานช์:
- **Relay URL**: `https://line-trade-relay.<your-subdomain>.workers.dev`
- **HMAC Key**: `<your-32-byte-hex-key>` (เหมือนใน config.yaml)
- **Group Filter**: `DuangTrader` (หรือชื่อกลุ่มที่แน่นอน)
- กด **Test Connection** → ควรขึ้น "เชื่อมต่อสำเร็จ ✅"
- กด **Save**

### 5. Verify Working
- ส่งข้อความทดสอบในกลุ่ม DuangTrader: `SELL XAUUSD Entry 3754-3757 SL 3760 TP 3750`
- ดู log ในแอป (หรือ Cloudflare Worker logs) → ควรเห็น `ingest ok`

---

## 🔧 Troubleshooting

| อาการ | สาเหตุ / แก้ |
|--------|-------------|
| "Notification Access" เปิดไม่ได้ | Reboot โทรศัพท์ → ลองใหม่ |
| Service หยุดพอหน้าจอปิด | Battery → Unrestricted ไม่ครบ → ตรวจซ้ำ |
| Test Connection failed | Relay URL ผิด / HMAC Key ผิด / Worker ไม่ได้ deploy |
| ข้อความไม่ส่ง | Group Filter ไม่ตรง (case-sensitive) / LINE package name เปลี่ยน |
| Duplicate messages | Worker deduplication by `ts` — ต้อง unique |

---

## 📊 Monitor
- **Cloudflare Dashboard** → Workers → `line-trade-relay` → Logs
- **Worker Health**: `https://xxx.workers.dev/health`
- **Stats**: `https://xxx.workers.dev/stats`

---

## 🔄 Update APK
Uninstall เก่า → Install ใหม่ → Config จะหาย (ต้องกรอกใหม่) → SharedPreferences ไม่ migrate ระหว่าง version