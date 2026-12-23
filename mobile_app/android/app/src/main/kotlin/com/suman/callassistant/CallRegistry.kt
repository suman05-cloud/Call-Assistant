package com.suman.callassistant

import android.telecom.Call
import android.telecom.TelecomManager
import io.flutter.plugin.common.EventChannel

/** Accessed only on Android's main thread. Never persists phone numbers. */
object CallRegistry {
    private var sequence = 0
    val calls = linkedMapOf<String, Call>()
    var sink: EventChannel.EventSink? = null
    private val events = ArrayDeque<Map<String, Any?>>()

    fun add(call: Call): String {
        val id = (++sequence).toString()
        calls[id] = call
        return id
    }

    fun state(call: Call): String = when (call.state) {
        Call.STATE_RINGING -> "RINGING"
        Call.STATE_ACTIVE -> "ACTIVE"
        Call.STATE_DISCONNECTED -> "DISCONNECTED"
        Call.STATE_DISCONNECTING -> "DISCONNECTING"
        Call.STATE_CONNECTING -> "CONNECTING"
        Call.STATE_DIALING -> "DIALING"
        Call.STATE_HOLDING -> "HOLDING"
        Call.STATE_SELECT_PHONE_ACCOUNT -> "SELECT_PHONE_ACCOUNT"
        else -> "OTHER_${call.state}"
    }

    fun snapshot(): List<Map<String, Any?>> = calls.map { (id, call) ->
        val details = call.details
        val number = if (details.handlePresentation == TelecomManager.PRESENTATION_ALLOWED) details.handle?.schemeSpecificPart else null
        val name = details.contactDisplayName ?: details.callerDisplayName
        mapOf("id" to id, "state" to state(call),
            "number" to number,
            "callerName" to name,
            "direction" to when (details.callDirection) {
                Call.Details.DIRECTION_INCOMING -> "INCOMING"
                Call.Details.DIRECTION_OUTGOING -> "OUTGOING"
                else -> "UNKNOWN"
            })
    }

    fun emit(event: String, id: String? = null, locked: Boolean? = null) {
        val item = mapOf("event" to event, "id" to id, "locked" to locked,
            "timestampMs" to System.currentTimeMillis(), "calls" to snapshot())
        events.addLast(item)
        while (events.size > 100) events.removeFirst()
        sink?.success(item)
    }

    fun replay() {
        events.forEach { sink?.success(it) }
        sink?.success(mapOf("event" to "SNAPSHOT", "calls" to snapshot()))
    }
}
