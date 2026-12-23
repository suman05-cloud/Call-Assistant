package com.suman.callassistant

import android.Manifest
import android.app.KeyguardManager
import android.app.NotificationManager
import android.app.role.RoleManager
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.telecom.TelecomManager
import android.telecom.VideoProfile
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel
import kotlin.math.sqrt

class MainActivity : FlutterActivity() {
    private var probing = false
    private var assistantBridge: AssistantBridge? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        assistantBridge = AssistantBridge(this, flutterEngine)
        EventChannel(flutterEngine.dartExecutor.binaryMessenger, "suman/call_events")
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, sink: EventChannel.EventSink) {
                    CallRegistry.sink = sink
                    CallRegistry.replay()
                }
                override fun onCancel(arguments: Any?) { CallRegistry.sink = null }
            })
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "suman/capabilities")
            .setMethodCallHandler { request, result ->
                try {
                    when (request.method) {
                        "snapshot" -> result.success(snapshot())
                        "requestPermissions" -> {
                            val wanted = mutableListOf(Manifest.permission.READ_PHONE_STATE, Manifest.permission.RECORD_AUDIO, Manifest.permission.CALL_PHONE)
                            if (Build.VERSION.SDK_INT >= 33) wanted.add(Manifest.permission.POST_NOTIFICATIONS)
                            val missing = wanted.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
                            if (missing.isNotEmpty()) requestPermissions(missing.toTypedArray(), 12)
                            result.success(mapOf("requested" to missing, "note" to "Refresh after responding to Android prompts"))
                        }
                        "requestDialerRole" -> {
                            val manager = getSystemService(RoleManager::class.java)
                            if (!manager.isRoleAvailable(RoleManager.ROLE_DIALER)) result.error("UNSUPPORTED", "Dialer role is unavailable", null)
                            else if (manager.isRoleHeld(RoleManager.ROLE_DIALER)) result.success("Already default dialer")
                            else {
                                startActivityForResult(manager.createRequestRoleIntent(RoleManager.ROLE_DIALER), 13)
                                result.success("Android role request opened; refresh after choosing")
                            }
                        }
                        "answer", "disconnect" -> {
                            val call = CallRegistry.calls[request.argument<String>("id")]
                                ?: throw IllegalStateException("Call no longer exists")
                            if (request.method == "answer") {
                                check(call.state == android.telecom.Call.STATE_RINGING) { "Call is not ringing" }
                                call.answer(VideoProfile.STATE_AUDIO_ONLY)
                            } else call.disconnect()
                            result.success("Requested; confirm the resulting state in the event log")
                        }
                        "dial" -> {
                            val number = request.argument<String>("number")?.trim().orEmpty()
                            require(number.isNotEmpty() && number.length <= 80) { "Enter a phone number" }
                            getSystemService(TelecomManager::class.java).placeCall(Uri.fromParts("tel", number, null), Bundle())
                            result.success("Call requested through Android Telecom")
                        }
                        "probeMicrophone" -> {
                            check(request.argument<Boolean>("consent") == true) { "Consent is required" }
                            check(checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { "Grant microphone permission first" }
                            check(!probing) { "Probe already running" }
                            probing = true
                            probe(result)
                        }
                        else -> result.notImplemented()
                    }
                } catch (e: Exception) { result.error("TEST_ERROR", e.message, null) }
            }
    }

    private fun snapshot(): Map<String, Any?> {
        val manager = getSystemService(RoleManager::class.java)
        val notifications = getSystemService(NotificationManager::class.java)
        return mapOf(
            "owner" to "Suman", "device" to "${Build.MANUFACTURER} ${Build.MODEL}", "androidApi" to Build.VERSION.SDK_INT,
            "dialerRoleHeld" to manager.isRoleHeld(RoleManager.ROLE_DIALER),
            "locked" to getSystemService(KeyguardManager::class.java).isKeyguardLocked,
            "notificationsEnabled" to notifications.areNotificationsEnabled(),
            "fullScreenIntentAllowed" to if (Build.VERSION.SDK_INT >= 34) notifications.canUseFullScreenIntent() else true,
            "microphonePermission" to (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED),
            "directCallerAudio" to "UNSUPPORTED: privileged CAPTURE_AUDIO_OUTPUT required",
            "telephoneUplinkInjection" to "UNSUPPORTED: no public ordinary-app transport",
            "calls" to CallRegistry.snapshot(), "dialIntentNumber" to intent?.data?.schemeSpecificPart)
    }

    private fun probe(result: MethodChannel.Result) {
        val activeAtStart = CallRegistry.calls.values.any { it.state == android.telecom.Call.STATE_ACTIVE }
        Thread {
            var recorder: AudioRecord? = null
            try {
                val min = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
                check(min > 0) { "16 kHz mono is unsupported" }
                recorder = AudioRecord(MediaRecorder.AudioSource.MIC, 16000, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, maxOf(min, 4096))
                check(recorder.state == AudioRecord.STATE_INITIALIZED) { "AudioRecord failed to initialize" }
                recorder.startRecording()
                check(recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING) { "Microphone did not start" }
                val buffer = ShortArray(1024)
                var count = 0L
                var energy = 0.0
                val deadline = SystemClock.elapsedRealtime() + 3000
                while (SystemClock.elapsedRealtime() < deadline) {
                    val n = recorder.read(buffer, 0, buffer.size, AudioRecord.READ_NON_BLOCKING)
                    check(n >= 0) { "Audio read failed: $n" }
                    for (i in 0 until n) { val value = buffer[i].toDouble(); energy += value * value }
                    count += n
                    buffer.fill(0)
                    if (n == 0) Thread.sleep(10)
                }
                val rms = if (count > 0) sqrt(energy / count) else 0.0
                runOnUiThread {
                    probing = false
                    result.success(mapOf("samples" to count, "rms" to rms, "activeCallAtStart" to activeAtStart,
                        "observation" to if (count == 0L) "NO_SAMPLES" else if (rms == 0.0) "SILENCE_ONLY" else "NONZERO_MIC_SAMPLES",
                        "remoteCallerCapture" to "NOT_PROVEN", "rawAudioSaved" to false))
                }
            } catch (e: Exception) {
                runOnUiThread { probing = false; result.error("MIC_PROBE_FAILED", e.message, null) }
            } finally {
                try { recorder?.stop() } catch (_: Exception) { }
                recorder?.release()
            }
        }.start()
    }

    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); setIntent(intent) }
    override fun onPause() { assistantBridge?.stop(); super.onPause() }
    override fun onDestroy() { assistantBridge?.dispose(); super.onDestroy() }
}
