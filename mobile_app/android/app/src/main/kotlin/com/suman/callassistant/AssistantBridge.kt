package com.suman.callassistant

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.pm.PackageManager
import android.media.*
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel
import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Debug USB provisioning, Keystore credentials and foreground-only prototype audio. */
class AssistantBridge(private val activity: MainActivity, engine: FlutterEngine) {
    companion object { var current: AssistantBridge? = null }
    @Volatile private var recording = false
    private var recordThread: Thread? = null
    private var sink: EventChannel.EventSink? = null
    private var track: AudioTrack? = null

    init {
        current = this
        EventChannel(engine.dartExecutor.binaryMessenger, "suman/microphone").setStreamHandler(object: EventChannel.StreamHandler {
            override fun onListen(args: Any?, events: EventChannel.EventSink) { sink = events }
            override fun onCancel(args: Any?) { stop(); sink = null }
        })
        MethodChannel(engine.dartExecutor.binaryMessenger, "suman/assistant").setMethodCallHandler { call, result ->
            try {
                when(call.method) {
                    "configuration" -> result.success(configuration())
                    "setAutoAnswerConfig" -> {
                        val enabled = call.argument<Boolean>("enabled") ?: false
                        val bridgeConnected = call.argument<Boolean>("bridgeConnected") ?: false
                        val delaySeconds = (call.argument<Int>("delaySeconds") ?: 3).coerceIn(1, 20)
                        val bypass = call.argument<List<String>>("bypassNumbers").orEmpty()
                            .map { it.filter(Char::isDigit) }.filter { it.isNotEmpty() }.toSet()
                        activity.getSharedPreferences("assistant_prefs", 0).edit()
                            .putBoolean("ai_auto_answer", enabled)
                            .putBoolean("bridge_connected", bridgeConnected)
                            .putInt("answer_delay_seconds", delaySeconds)
                            .putStringSet("bypass_numbers", bypass)
                            .apply()
                        result.success(true)
                    }
                    "getAutoAnswerConfig" -> {
                        val prefs = activity.getSharedPreferences("assistant_prefs", 0)
                        result.success(mapOf(
                            "enabled" to prefs.getBoolean("ai_auto_answer", false),
                            "bridgeConnected" to prefs.getBoolean("bridge_connected", false),
                            "delaySeconds" to prefs.getInt("answer_delay_seconds", 3),
                        ))
                    }
                    "saveConfiguration" -> {
                        save(call.argument<String>("json") ?: error("Missing configuration"))
                        result.success(true)
                    }
                    "startRecording" -> {
                        check(call.argument<Boolean>("consent") == true) { "Consent required" }
                        check(CallRegistry.calls.isEmpty()) { "Voice prototype is disabled during telephone calls" }
                        check(activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { "Grant microphone permission in diagnostics" }
                        check(!recording) { "Already recording" }
                        stopPlayback()
                        recording = true
                        startRecording()
                        result.success(true)
                    }
                    "stopRecording" -> {
                        recording = false
                        Thread {
                            recordThread?.join(1500)
                            activity.runOnUiThread { result.success(true) }
                        }.start()
                    }
                    "play" -> { play(call.argument<ByteArray>("wav") ?: error("Missing audio")); result.success(true) }
                    "stop" -> { stop(); result.success(true) }
                    "notify" -> {
                        val manager = activity.getSystemService(NotificationManager::class.java)
                        manager.createNotificationChannel(NotificationChannel("summaries", "Assistant messages", NotificationManager.IMPORTANCE_HIGH))
                        val text = call.argument<String>("text")?.take(200) ?: "New conversation summary"
                        val notification = Notification.Builder(activity, "summaries")
                            .setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle("Suman's assistant")
                            .setContentText(text).setVisibility(Notification.VISIBILITY_PRIVATE).setAutoCancel(true).build()
                        manager.notify(202, notification)
                        result.success(true)
                    }
                    else -> result.notImplemented()
                }
            } catch(e: Exception) { result.error("ASSISTANT_ERROR", e.message, null) }
        }
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (!store.containsAlias("suman-backend")) {
            KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
                init(KeyGenParameterSpec.Builder("suman-backend", KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
            }.generateKey()
        }
        return store.getKey("suman-backend", null) as SecretKey
    }

    private fun save(value: String) {
        val data = JSONObject(value)
        require(data.getString("url").startsWith("https://")) { "HTTPS is required" }
        require(data.getString("token").length >= 32 && data.getString("certificate").contains("BEGIN CERTIFICATE")) { "Invalid pairing" }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        val encrypted = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        activity.getSharedPreferences("backend", 0).edit()
            .putString("iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString("data", Base64.encodeToString(encrypted, Base64.NO_WRAP)).commit()
    }

    private fun configuration(): String? {
        // Provisioned with adb run-as into this debug app's private directory, never exported storage.
        val incoming = File(activity.filesDir, "pairing.json")
        if (incoming.exists()) {
            try { save(incoming.readText()) } finally { incoming.delete() }
        }
        val prefs = activity.getSharedPreferences("backend", 0)
        val data = prefs.getString("data", null) ?: return null
        val iv = Base64.decode(prefs.getString("iv", ""), Base64.NO_WRAP)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, iv)) }
        return cipher.doFinal(Base64.decode(data, Base64.NO_WRAP)).toString(Charsets.UTF_8)
    }

    private fun startRecording() {
        recordThread = Thread {
            var recorder: AudioRecord? = null
            try {
                val min = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
                check(min > 0) { "16 kHz PCM unavailable" }
                recorder = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, 16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, 8192))
                check(recorder.state == AudioRecord.STATE_INITIALIZED) { "Microphone initialization failed" }
                recorder.startRecording()
                val bytes = ByteArray(2048)
                var total = 0
                val deadline = android.os.SystemClock.elapsedRealtime() + 30000
                while(recording && android.os.SystemClock.elapsedRealtime() < deadline && total < 960000) {
                    val n = recorder.read(bytes, 0, minOf(bytes.size, 960000-total), AudioRecord.READ_NON_BLOCKING)
                    check(n >= 0) { "Microphone read error: $n" }
                    if (n > 0) {
                        val frame = bytes.copyOf(n)
                        activity.runOnUiThread { sink?.success(mapOf("type" to "pcm", "data" to frame)) }
                        total += n
                    } else Thread.sleep(10)
                }
                bytes.fill(0)
            } catch(e: Exception) {
                activity.runOnUiThread { sink?.success(mapOf("type" to "error", "message" to (e.message ?: "Microphone failed"))) }
            } finally {
                recording = false
                try { recorder?.stop() } catch(_: Exception) { }
                recorder?.release()
                activity.runOnUiThread { sink?.success(mapOf("type" to "stopped")) }
            }
        }.apply { start() }
    }

    private fun play(wav: ByteArray) {
        check(CallRegistry.calls.isEmpty() && !recording) { "Stop recording/calling before playback" }
        require(wav.size in 44..8000000 && String(wav, 0, 4) == "RIFF") { "Invalid WAV" }
        val buffer = ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN)
        var rate = 0
        var channels = 0
        var bits = 0
        var offset = 12
        var start = -1
        var size = 0
        while(offset + 8 <= wav.size) {
            val chunk = String(wav, offset, 4)
            val length = buffer.getInt(offset+4)
            require(length >= 0 && length <= wav.size-offset-8) { "Invalid WAV chunk" }
            if (chunk == "fmt " && length >= 16) {
                require(buffer.getShort(offset+8).toInt() == 1) { "PCM WAV required" }
                channels = buffer.getShort(offset+10).toInt()
                rate = buffer.getInt(offset+12)
                bits = buffer.getShort(offset+22).toInt()
            }
            if (chunk == "data") { start = offset+8; size = length; break }
            offset += 8 + length + length%2
        }
        require(start >= 0 && channels == 1 && bits == 16 && rate in 8000..48000) { "Unsupported WAV format" }
        stopPlayback()
        val player = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setBufferSizeInBytes(size).setTransferMode(AudioTrack.MODE_STATIC).build()
        check(player.write(wav, start, size) == size) { "Audio buffer write failed" }
        track = player
        player.play()
    }

    private fun stopPlayback() { track?.let { try { it.stop() } catch(_: Exception) { }; it.release() }; track = null }
    fun stop() { recording = false; stopPlayback() }
    fun dispose() { stop(); sink = null; if (current === this) current = null }
}
