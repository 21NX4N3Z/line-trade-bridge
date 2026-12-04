package com.x4n3z.linebridge

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity

class ConfigActivity : AppCompatActivity() {

    companion object {
        const val PREFS = "LineBridgePrefs"
        const val KEY_RELAY_URL = "relay_url"
        const val KEY_HMAC_KEY = "hmac_key"
        const val KEY_GROUP_FILTER = "group_filter"
        const val ACTION_CONFIG_CHANGED = "com.x4n3z.linebridge.CONFIG_CHANGED"
    }

    private lateinit var prefs: SharedPreferences
    private lateinit var etRelayUrl: EditText
    private lateinit var etHmacKey: EditText
    private lateinit var etGroupFilter: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_config)

        prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        etRelayUrl = findViewById(R.id.etRelayUrl)
        etHmacKey = findViewById(R.id.etHmacKey)
        etGroupFilter = findViewById(R.id.etGroupFilter)

        // Load current
        etRelayUrl.setText(prefs.getString(KEY_RELAY_URL, ""))
        etHmacKey.setText(prefs.getString(KEY_HMAC_KEY, ""))
        etGroupFilter.setText(prefs.getString(KEY_GROUP_FILTER, "DuangTrader"))

        findViewById<Button>(R.id.btnSave).setOnClickListener { save() }
        findViewById<Button>(R.id.btnTest).setOnClickListener { testConnection() }
    }

    private fun save() {
        val url = etRelayUrl.text.toString().trim()
        val key = etHmacKey.text.toString().trim()
        val group = etGroupFilter.text.toString().trim()

        if (url.isEmpty() || key.isEmpty()) {
            Toast.makeText(this, "กรอก Relay URL และ HMAC Key ให้ครบ", Toast.LENGTH_SHORT).show()
            return
        }

        prefs.edit()
            .putString(KEY_RELAY_URL, url)
            .putString(KEY_HMAC_KEY, key)
            .putString(KEY_GROUP_FILTER, group)
            .apply()

        // Broadcast to service
        sendBroadcast(Intent(ACTION_CONFIG_CHANGED))
        Toast.makeText(this, "บันทึกแล้ว", Toast.LENGTH_SHORT).show()
    }

    private fun testConnection() {
        val url = etRelayUrl.text.toString().trim()
        if (url.isEmpty()) return

        Thread {
            try {
                java.net.URL("$url/health").openConnection().apply {
                    connectTimeout = 5000
                    readTimeout = 5000
                    inputStream.use { it.readText() }
                }
                runOnUiThread { Toast.makeText(this@ConfigActivity, "เชื่อมต่อสำเร็จ ✅", Toast.LENGTH_SHORT).show() }
            } catch (e: Exception) {
                runOnUiThread { Toast.makeText(this@ConfigActivity, "เชื่อมต่อล้มเหลว: ${e.message}", Toast.LENGTH_LONG).show() }
            }
        }.start()
    }
}