package com.x4n3z.linebridge

import android.app.Notification
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.os.Build
import android.os.Bundle
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Base64
import android.util.Log
import androidx.annotation.RequiresApi
import com.google.gson.Gson
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

@RequiresApi(Build.VERSION_CODES.JELLY_BEAN_MR2)
class LineNotifListener : NotificationListenerService() {

    companion object {
        const val TAG = "LineBridge"
        const val PREFS = "LineBridgePrefs"
        const val KEY_RELAY_URL = "relay_url"
        const val KEY_HMAC_KEY = "hmac_key"
        const val KEY_GROUP_FILTER = "group_filter"
        const val ACTION_CONFIG_CHANGED = "com.x4n3z.linebridge.CONFIG_CHANGED"
    }

    private lateinit var prefs: SharedPreferences
    private val gson = Gson()
    private val hmac: Mac by lazy { Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(hmacKey.toByteArray(), "HmacSHA256")) } }
    private var hmacKey: String = ""
    private var relayUrl: String = ""
    private var groupFilter: String = "DuangTrader"

    override fun onCreate() {
        super.onCreate()
        prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        loadConfig()
        registerConfigReceiver()
        startForegroundService()
    }

    private fun loadConfig() {
        relayUrl = prefs.getString(KEY_RELAY_URL, "") ?: return
        hmacKey = prefs.getString(KEY_HMAC_KEY, "") ?: return
        groupFilter = prefs.getString(KEY_GROUP_FILTER, "DuangTrader") ?: "DuangTrader"
        try {
            hmac.init(SecretKeySpec(hmacKey.toByteArray(), "HmacSHA256"))
        } catch (e: Exception) {
            Log.e(TAG, "HMAC init failed", e)
        }
    }

    private fun registerConfigReceiver() {
        val filter = IntentFilter(ACTION_CONFIG_CHANGED)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver({ _, _ -> loadConfig() }, filter, RECEIVER_NOT_EXPORTED)
        } else {
            registerReceiver({ _, _ -> loadConfig() }, filter)
        }
    }

    private fun startForegroundService() {
        val notification = Notification.Builder(this, "line_bridge_channel")
            .setContentTitle("LINE Trade Bridge")
            .setContentText("Listening for DuangTrader signals...")
            .setSmallIcon(R.drawable.ic_notification)
            .setPriority(Notification.PRIORITY_LOW)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setOngoing(true)
            .build()
        startForeground(1, notification)
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (relayUrl.isEmpty() || hmacKey.isEmpty()) return

        val pkg = sbn.packageName
        if (!pkg.startsWith("com.linecorp") && !pkg.startsWith("jp.naver.line")) return

        val extras = sbn.notification.extras
        val text = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString() ?: ""
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: ""
        val groupName = extras.getString(Notification.EXTRA_GROUP_SUMMARY) ?: ""

        // Filter by group name
        if (groupFilter.isNotBlank() && !groupName.contains(groupFilter, true)) return

        // Filter trade-related
        if (!isTradeRelated(text) && !isTradeRelated(title)) return

        val payload = mapOf(
            "sender" to title.takeIf { it.isNotBlank() } ?: "Unknown",
            "text" to text,
            "group" to groupName,
            "ts" to java.time.Instant.now().toString(),
            "raw" to extractRawExtras(extras)
        )

        sendToRelay(payload)
    }

    private fun isTradeRelated(text: String): Boolean {
        val tl = text.lowercase()
        return tl.contains("xau") || tl.contains("gold") || tl.contains("ทอง") ||
               tl.contains("buy") || tl.contains("sell") || tl.contains("long") || tl.contains("short") ||
               tl.contains("entry") || tl.contains("zone") || tl.contains("sl") || tl.contains("tp") ||
               tl.contains("stop") || tl.contains("target") || tl.contains("tp1") || tl.contains("tp2") || tl.contains("tp3") ||
               tl.contains("เข้า") || tl.contains("โซน") || tl.contains("หยุด") || tl.contains("เป้า") ||
               tl.matches(Regex("^[\\s]*[+\\-]?\\d+[\\s]*$")) || // numbers only
               tl.matches(Regex("^\\s*[sb]\\s*$")) || // S/B
               tl.matches(Regex("^\\s*\\d{2}-\\d{2}\\s*$")) // 57-60
    }

    private fun extractRawExtras(extras: Bundle): Map<String, String> {
        val map = mutableMapOf<String, String>()
        for (key in extras.keySet()) {
            val value = extras.get(key)
            map[key] = when (value) {
                is String -> value
                is CharSequence -> value.toString()
                else -> value?.toString() ?: ""
            }
        }
        return map
    }

    private fun sendToRelay(payload: Map<String, Any>) {
        Thread {
            try {
                val json = gson.toJson(payload)
                val body = json.toByteArray(StandardCharsets.UTF_8)
                val signature = Base64.encodeToString(hmac.doFinal(body), Base64.NO_WRAP)

                val url = URL("$relayUrl/ingest")
                val conn = url.openConnection() as HttpURLConnection
                conn.requestMethod = "POST"
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setRequestProperty("X-Signature", signature)
                conn.doOutput = true
                conn.connectTimeout = 10000
                conn.readTimeout = 10000

                conn.outputStream.write(body)
                conn.outputStream.flush()

                val responseCode = conn.responseCode
                if (responseCode != 200) {
                    Log.w(TAG, "Relay responded $responseCode: ${conn.errorStream?.readText()}")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Send failed", e)
            }
        }.start()
    }

    override fun onDestroy() {
        super.onDestroy()
        // Foreground service keeps running
    }
}