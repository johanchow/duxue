package com.duxue.app

import android.app.Activity
import com.aliyun.auikits.aiagent.ARTCAICallDepositEngineImpl
import com.aliyun.auikits.aiagent.ARTCAICallEngine
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel

internal class LiveTalkBridge(private val activity: Activity, messenger: BinaryMessenger) {
    private val channel = MethodChannel(messenger, "duxue/live_talk")
    private var engine: ARTCAICallEngine? = null

    init {
        channel.setMethodCallHandler { call, result ->
            try {
                when (call.method) {
                    "join" -> join(call)
                    "end" -> close()
                    "speechRate" -> {
                        val rate = call.arguments as Double
                        require(rate in 0.5..2.0)
                        return@setMethodCallHandler result.success(engine?.updateTtsSpeechRate(rate) == true)
                    }
                    "manual" -> check(engine?.enablePushToTalk(call.arguments as Boolean) == true)
                    "beginTurn" -> check(engine?.startPushToTalk() == true)
                    "finishTurn" -> check(engine?.finishPushToTalk() == true)
                    "mute" -> check(engine?.muteMicrophone(call.arguments as Boolean) == true)
                    "speaker" -> check(engine?.enableSpeaker(call.arguments as Boolean) == true)
                    else -> return@setMethodCallHandler result.notImplemented()
                }
                result.success(null)
            } catch (_: Exception) {
                if (call.method == "join") close()
                result.error("rtc", "Audio operation failed", null)
            }
        }
    }

    private fun join(call: MethodCall) {
        check(engine == null)
        fun field(key: String) = requireNotNull(call.argument<String>(key))
        val userId = field("user_id")
        val agentId = field("agent_user_id")
        val rtc = ARTCAICallDepositEngineImpl(activity.applicationContext, userId)
        engine = rtc
        rtc.setEngineCallback(object : ARTCAICallEngine.IARTCAICallEngineCallback() {
            fun emit(name: String, data: Any? = null) = activity.runOnUiThread {
                if (engine === rtc) channel.invokeMethod(name, data)
            }
            override fun onPushToTalk(enabled: Boolean) = emit("manual", enabled.toString())
            override fun onUserSpeaking(speaking: Boolean) = emit("localSpeech", speaking)
            override fun onVoiceVolumeChanged(uid: String?, volume: Int) {
                if (volume < 5) return
                if (uid == agentId) emit("agentVolume")
                else if (uid.isNullOrEmpty() || uid == userId) emit("localVolume")
            }
            override fun onCallBegin() = emit("connected")
            override fun onAgentDataChannelAvailable() = emit("dataReady")
            override fun onCallEnd() = emit("ended")
            override fun onErrorOccurs(code: ARTCAICallEngine.AICallErrorCode) = emit("error")
            override fun onReceivedAgentCustomMessage(data: String) = emit("message", data)
            override fun onAIAgentSubtitleNotify(text: String, end: Boolean, id: Int) =
                emit("caption", mapOf("id" to id, "text" to text, "end" to end))
        })
        rtc.init(ARTCAICallEngine.ARTCAICallConfig())
        rtc.setAICallAgentType(ARTCAICallEngine.ARTCAICallAgentType.VoiceAgent)
        rtc.call(field("token"), field("instance_id"), field("agent_user_id"), field("channel_id"))
    }

    private fun close() {
        val rtc = engine ?: return
        engine = null
        try { rtc.handup(false) } finally { rtc.destroy() }
    }

    fun dispose() {
        channel.setMethodCallHandler(null)
        close()
    }
}
