import ARTCAICallKit
import Flutter
import UIKit

public final class LiveTalkPlugin: NSObject, FlutterPlugin, ARTCAICallEngineDelegate {
    private let channel: FlutterMethodChannel
    private var engine: ARTCAICallEngineInterface?

    private init(_ messenger: FlutterBinaryMessenger) {
        channel = FlutterMethodChannel(name: "duxue/live_talk", binaryMessenger: messenger)
        super.init()
    }

    public static func register(with registrar: FlutterPluginRegistrar) {
        let plugin = LiveTalkPlugin(registrar.messenger())
        registrar.addMethodCallDelegate(plugin, channel: plugin.channel)
    }

    public func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
        let failure = FlutterError(code: "rtc", message: "Audio operation failed", details: nil)
        switch call.method {
        case "join":
            guard engine == nil, let room = call.arguments as? [String: String],
                  let user = room["user_id"], let token = room["token"],
                  let template = room["agent_id"], let agent = room["agent_user_id"],
                  let channelId = room["channel_id"], let instance = room["instance_id"]
            else { result(failure); return }
            let rtc = ARTCAICallEngineFactory.createEngine()
            engine = rtc
            rtc.delegate = self
            let info = ARTCAICallAgentInfo(agentId: template, agentType: .VoiceAgent,
                                           channelId: channelId, uid: agent, instanceId: instance)
            rtc.call(userId: user, token: token, agentInfo: info) { error in
                DispatchQueue.main.async { result(error == nil ? nil : failure) }
            }
        case "end":
            close()
            result(nil)
        case "speechRate":
            guard let rate = call.arguments as? Double, (0.5...2.0).contains(rate)
            else { result(failure); return }
            result(engine?.updateTtsSpeechRate(rate: rate) == true)
        case "manual":
            guard let flag = call.arguments as? Bool, engine?.enablePushToTalk(enable: flag) == true
            else { result(failure); return }
            result(nil)
        case "beginTurn":
            guard engine?.startPushToTalk() == true else { result(failure); return }
            result(nil)
        case "finishTurn":
            guard engine?.finishPushToTalk() == true else { result(failure); return }
            result(nil)
        case "mute":
            guard let flag = call.arguments as? Bool, engine?.muteMicrophone(mute: flag) == true
            else { result(failure); return }
            result(nil)
        case "speaker":
            guard let flag = call.arguments as? Bool, engine?.enableSpeaker(enable: flag) == true
            else { result(failure); return }
            result(nil)
        default: result(FlutterMethodNotImplemented)
        }
    }

    private func close() {
        engine?.delegate = nil
        engine?.handup(false)
        engine?.destroy()
        engine = nil
    }

    public func detachFromEngine(for registrar: FlutterPluginRegistrar) { close() }

    private func emit(_ name: String, _ value: Any? = nil) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self, self.engine != nil else { return }
            self.channel.invokeMethod(name, arguments: value)
        }
    }

    public func onPushToTalk(enable: Bool) { emit("manual", String(enable)) }
    public func onCallBegin() { emit("connected") }
    public func onAgentDataChannelAvailable() { emit("dataReady") }
    public func onCallEnd() { emit("ended") }
    public func onErrorOccurs(code: ARTCAICallErrorCode) { emit("error") }
    public func onReceivedAgentCustomMessage(data: [String: Any]?) { emit("message", data) }
    public func onVoiceAgentSubtitleNotify(text: String, isSentenceEnd: Bool, userAsrSentenceId: Int) {
        emit("caption", ["id": userAsrSentenceId, "text": text, "end": isSentenceEnd])
    }
}
