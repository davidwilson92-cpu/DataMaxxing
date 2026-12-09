import SwiftUI

@main
struct ZovaApp: App {
    var body: some Scene {
        WindowGroup {
            #if DEBUG
            if ProcessInfo.processInfo.arguments.contains("--test-launch-screen") {
                LaunchScreenTestHost()
            } else if ProcessInfo.processInfo.arguments.contains("--isolated-purchase-control") {
                PurchaseControlRoot()
            } else {
                launchRoot
            }
            #else
            launchRoot
            #endif
        }
    }

    @ViewBuilder private var launchRoot: some View {
        if PurchaseControlGate.enabled(server: ZovaConfiguration.bundled.base,
            buildSetting: Bundle.main.object(forInfoDictionaryKey: "ZovaPurchaseControl") as? String) {
            PurchaseControlRoot()
        } else {
            NativeProductRoot()
        }
    }
}
