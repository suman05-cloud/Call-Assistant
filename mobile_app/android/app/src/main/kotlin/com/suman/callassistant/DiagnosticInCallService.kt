package com.suman.callassistant

import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.telecom.Call
import android.telecom.CallAudioState
import android.telecom.InCallService
import android.telecom.TelecomManager
import android.telecom.VideoProfile
import android.telephony.PhoneNumberUtils

class DiagnosticInCallService : InCallService() {
    private val callbacks = mutableMapOf<Call, Pair<String, Call.Callback>>()
    private val pendingAutoAnswer = mutableMapOf<String, Runnable>()
    private val aiHandledIds = mutableSetOf<String>()
    private val handler = Handler(Looper.getMainLooper())
    private val notificationId = 101

    override fun onCreate() {
        super.onCreate()
        current = this
    }

    override fun onCallAdded(call: Call) {
        super.onCallAdded(call)
        AssistantBridge.current?.stop()
        val id = CallRegistry.add(call)
        val callback = object : Call.Callback() {
            override fun onStateChanged(call: Call, state: Int) {
                CallRegistry.emit("STATE_${CallRegistry.state(call)}", id, locked())
                if (state == Call.STATE_ACTIVE && aiHandledIds.contains(id)) {
                    @Suppress("DEPRECATION")
                    setAudioRoute(CallAudioState.ROUTE_SPEAKER)
                    CallRegistry.emit("AI_CALL_ACTIVE", id, locked())
                }
                refreshNotification()
            }

            override fun onDetailsChanged(call: Call, details: Call.Details) {
                CallRegistry.emit("DETAILS_CHANGED", id, locked())
            }
        }
        callbacks[call] = id to callback
        call.registerCallback(callback)
        CallRegistry.emit("CALL_ADDED", id, locked())
        maybeScheduleAutoAnswer(call, id)
        refreshNotification()
    }

    private fun maybeScheduleAutoAnswer(call: Call, id: String) {
        if (call.state != Call.STATE_RINGING) return
        if (call.details.callDirection == Call.Details.DIRECTION_OUTGOING) return
        if (isEmergencyCall(call)) return

        val prefs = getSharedPreferences("assistant_prefs", 0)
        val aiEnabled = prefs.getBoolean("ai_auto_answer", false)
        if (!aiEnabled) return

        val number = if (call.details.handlePresentation == TelecomManager.PRESENTATION_ALLOWED) {
            call.details.handle?.schemeSpecificPart.orEmpty()
        } else ""
        val digits = number.filter(Char::isDigit)
        val bypass = prefs.getStringSet("bypass_numbers", emptySet()).orEmpty()
        if (digits.isNotEmpty() && bypass.any { b -> digits == b || (digits.length >= 7 && b.length >= 7 && digits.takeLast(10) == b.takeLast(10)) }) {
            CallRegistry.emit("AI_SKIPPED_BYPASS", id, locked())
            return
        }

        val bridgeConnected = prefs.getBoolean("bridge_connected", false)
        if (!bridgeConnected) {
            CallRegistry.emit("AI_SKIPPED_BRIDGE_OFFLINE", id, locked())
            return
        }

        val delaySeconds = prefs.getInt("answer_delay_seconds", 3).coerceIn(1, 20)
        val task = Runnable {
            pendingAutoAnswer.remove(id)
            val live = CallRegistry.calls[id] ?: return@Runnable
            if (live.state == Call.STATE_RINGING && getSharedPreferences("assistant_prefs", 0).getBoolean("ai_auto_answer", false)) {
                aiHandledIds.add(id)
                live.answer(VideoProfile.STATE_AUDIO_ONLY)
                CallRegistry.emit("AI_AUTO_ANSWERED", id, locked())
            }
        }
        pendingAutoAnswer[id] = task
        handler.postDelayed(task, delaySeconds * 1000L)
    }

    private fun isEmergencyCall(call: Call): Boolean {
        if (call.details.hasProperty(Call.Details.PROPERTY_EMERGENCY_CALLBACK_MODE)) return true
        val number = call.details.handle?.schemeSpecificPart ?: return false
        @Suppress("DEPRECATION")
        return PhoneNumberUtils.isEmergencyNumber(number)
    }

    override fun onCallRemoved(call: Call) {
        callbacks.remove(call)?.let { (id, callback) ->
            pendingAutoAnswer.remove(id)?.let { handler.removeCallbacks(it) }
            call.unregisterCallback(callback)
            CallRegistry.calls.remove(id)
            if (aiHandledIds.remove(id)) {
                CallRegistry.emit("AI_CALL_ENDED", id, locked())
            }
            CallRegistry.emit(if (CallRegistry.calls.isEmpty()) "IDLE" else "CALL_REMOVED", id, locked())
        }
        refreshNotification()
        super.onCallRemoved(call)
    }

    private fun locked() = getSystemService(KeyguardManager::class.java).isKeyguardLocked

    private fun refreshNotification() {
        val manager = getSystemService(NotificationManager::class.java)
        if (CallRegistry.calls.isEmpty()) { manager.cancel(notificationId); return }
        manager.createNotificationChannel(NotificationChannel("calls", "Test calls", NotificationManager.IMPORTANCE_HIGH))
        val open = PendingIntent.getActivity(this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val ringing = CallRegistry.calls.values.any { it.state == Call.STATE_RINGING }
        val aiActive = CallRegistry.calls.keys.any { aiHandledIds.contains(it) }
        val title = when {
            ringing -> "Incoming call"
            aiActive -> "AI Assistant handling call (Speakerphone)"
            else -> "Call in progress"
        }
        val builder = Notification.Builder(this, "calls")
            .setSmallIcon(android.R.drawable.sym_call_incoming)
            .setContentTitle(title)
            .setContentText(if (aiActive) "Tap to monitor or end call" else "Tap to open call controls")
            .setCategory(Notification.CATEGORY_CALL)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setContentIntent(open)
            .setOngoing(true)
        if (ringing) builder.setFullScreenIntent(open, true)
        try { manager.notify(notificationId, builder.build()) }
        catch (_: SecurityException) { CallRegistry.emit("NOTIFICATION_PERMISSION_DENIED") }
    }

    override fun onDestroy() {
        pendingAutoAnswer.values.forEach { handler.removeCallbacks(it) }
        pendingAutoAnswer.clear()
        aiHandledIds.clear()
        callbacks.forEach { (call, pair) -> call.unregisterCallback(pair.second) }
        callbacks.clear()
        CallRegistry.calls.clear()
        CallRegistry.emit("SERVICE_DESTROYED")
        getSystemService(NotificationManager::class.java).cancel(notificationId)
        if (current === this) current = null
        super.onDestroy()
    }

    companion object {
        var current: DiagnosticInCallService? = null
    }
}
