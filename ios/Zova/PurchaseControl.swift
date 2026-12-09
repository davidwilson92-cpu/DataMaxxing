import StoreKit
import SwiftUI

enum PurchaseControlGate {
    static func enabled(server: URL, buildSetting: String?) -> Bool {
        buildSetting == "YES" && PurchaseInstallationCheck.enabled(server: server)
    }
}

/// This root does not construct NativeProductRoot until the tester leaves the
/// control. No Zova sign-in, catalogue, API client or recovery listener is started.
struct PurchaseControlRoot: View {
    @State private var openZova = false
    var body: some View {
        if openZova {
            NativeProductRoot()
        } else {
            IsolatedApplePurchaseView(openZova: { openZova = true })
        }
    }
}

struct IsolatedPurchaseOutcome {
    let message: String
    let codes: [String]
    let stopTesting: Bool

    // Deliberately has no delivery, account-binding or transaction.finish path.
    static func inspect(_ result: Result<Product.PurchaseResult, Error>) -> Self {
        do {
            switch try result.get() {
            case .userCancelled:
                return Self(message: "Apple returned cancellation. Record below whether you saw its confirmation sheet.", codes: [], stopTesting: false)
            case .pending:
                return Self(message: "Apple reports a pending purchase. Stop testing while it is pending; no Zova access was granted.", codes: [], stopTesting: true)
            case .success(.verified(let transaction)):
                let environment = transaction.environment == .sandbox ? "Sandbox" : transaction.environment == .production ? "Production" : "Xcode/other"
                return Self(message: "Apple returned a verified transaction. Environment: \(environment). Account token: \(transaction.appAccountToken == nil ? "absent" : "present"). Stop testing: this diagnostic did not grant Zova access or finish the transaction. A subscription may now exist. Contact support before another test.", codes: [], stopTesting: true)
            case .success(.unverified(_, let error)):
                return Self(message: "Apple returned an unverified transaction. Stop testing; no access was granted and the transaction was not finished.", codes: PurchaseSupportDetails.errorCodes(error), stopTesting: true)
            @unknown default:
                return Self(message: "Apple returned an unknown outcome. Stop testing and share the report.", codes: [], stopTesting: true)
            }
        } catch {
            return Self(message: "Apple returned an error before completing. Share the report below.", codes: PurchaseSupportDetails.errorCodes(error), stopTesting: false)
        }
    }
}

struct IsolatedApplePurchaseView: View {
    let openZova: () -> Void
    @AppStorage("zova.isolatedPurchase.stop") private var stopTesting = false
    @AppStorage("zova.isolatedPurchase.inFlight") private var interruptedAttempt = false
    @AppStorage("zova.isolatedPurchase.report") private var savedReport = ""
    @AppStorage("zova.isolatedPurchase.history") private var savedHistory = ""
    @State private var selected = AppleSubscriptions.productIDs[0]
    @State private var busy = false
    @State private var started: Date?
    @State private var startedUptime: TimeInterval?
    @State private var status = ""
    @State private var installation = ""
    @State private var connection = ""
    @State private var confirmation = "Not recorded"
    @State private var completedAttempt = false
    @State private var completedProductID: String?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text("Apple-only purchase test").font(.title.bold())
                    Text("This TestFlight check starts before Zova signs in. Choose a plan and tap Apple’s button. If Apple’s confirmation appears, tap Cancel or Close — do not confirm the subscription.")
                    Text("No Zova account token or custom purchase options are sent. This check does not activate Zova.").font(.footnote)
                    if stopTesting || (interruptedAttempt && !busy) {
                        Text("Testing paused after a successful, pending, interrupted or unknown transaction. Share the saved report with support before trying again.").accessibilityIdentifier("isolated-purchase-locked")
                    } else {
                        Picker("Plan", selection: $selected) {
                            Text("Basic Monthly").tag(AppleSubscriptions.productIDs[0])
                            Text("Basic Annual").tag(AppleSubscriptions.productIDs[1])
                            Text("Premium Monthly").tag(AppleSubscriptions.productIDs[2])
                            Text("Premium Annual").tag(AppleSubscriptions.productIDs[3])
                        }.disabled(busy)
                        // ID initializer independently loads the product. Do not add
                        // inAppPurchaseOptions, catalogue or account dependencies.
                        ProductView(id: selected, prefersPromotionalIcon: false)
                            .productViewStyle(.large)
                            .onInAppPurchaseStart { product in
                                busy = true
                                interruptedAttempt = true
                                completedAttempt = false
                                completedProductID = nil
                                confirmation = "Not recorded"
                                started = Date()
                                startedUptime = ProcessInfo.processInfo.systemUptime
                                status = "Waiting for Apple… If its confirmation appears, cancel it."
                                record("Apple-only purchase started; currency: \(product.priceFormatStyle.currencyCode)", product: product.id)
                            }
                            .onInAppPurchaseCompletion { product, result in
                                let outcome = IsolatedPurchaseOutcome.inspect(result)
                                stopTesting = outcome.stopTesting
                                status = outcome.message
                                record(outcome.message, product: product.id, codes: outcome.codes)
                                interruptedAttempt = false
                                busy = false
                                completedProductID = product.id
                                completedAttempt = true
                            }
                            // Keep Apple's view enabled during its own purchase;
                            // only independent diagnostics disable it.
                            .disabled(busy && !interruptedAttempt)
                    }
                    if !status.isEmpty { Text(status).accessibilityIdentifier("isolated-purchase-status") }
                    if completedAttempt {
                        Text("Did Apple’s confirmation appear?").font(.headline)
                        HStack {
                            Button("Yes, it appeared") { observed("Yes") }
                            Button("No confirmation") { observed("No") }
                        }.buttonStyle(.bordered)
                        Text("Your observation: \(confirmation)")
                    }
                    Divider()
                    DisclosureGroup("Separate installation and connection checks") {
                        VStack(alignment: .leading, spacing: 14) {
                            Text("Run these after the Apple-only purchase test. They are separate checks, not prerequisites for showing the purchase sheet.")
                            Button("Check Apple installation") { installationCheck(refresh: false) }.disabled(busy || stopTesting || interruptedAttempt)
                            Button("Refresh Apple installation") { installationCheck(refresh: true) }.disabled(busy || stopTesting || interruptedAttempt)
                            if !installation.isEmpty { Text(installation).font(.footnote) }
                            Button("Check Apple HTTPS connections") {
                                busy = true
                                Task { @MainActor in
                                    connection = await PurchaseConnectionCheck.run()
                                    record(connection)
                                    busy = false
                                }
                            }.disabled(busy || stopTesting || interruptedAttempt)
                            if !connection.isEmpty { Text(connection).font(.footnote) }
                        }
                    }
                    DisclosureGroup("Test with a different Apple sandbox account") {
                        VStack(alignment: .leading, spacing: 12) {
                            Text("This app cannot read or switch your Apple purchasing account. Signing into Zova does not change it. A fresh Sandbox Apple Account is a separate control, not a required fix.")
                            Text("Apple’s documented TestFlight setup uses Developer Mode, signing out of Media & Purchases, then signing into a Sandbox Apple Account under Developer settings. Do not sign out of iCloud or reset your keychain. If Developer settings are missing, stop and use the guide or contact support.")
                            Link("Apple’s TestFlight account guide", destination: URL(string: "https://developer.apple.com/help/app-store-connect/test-a-beta-version/testing-subscriptions-and-in-app-purchases-in-testflight")!)
                        }
                    }
                    if !savedReport.isEmpty {
                        ShareLink("Share test report", item: savedReport).accessibilityIdentifier("isolated-share-report")
                        DisclosureGroup("View saved report") { Text(savedReport).font(.caption.monospaced()).textSelection(.enabled) }
                    }
                    Text("The saved report contains timings, product IDs and error codes. It contains no account identifiers, receipts or passwords.").font(.footnote)
                    Button("Open Zova normally", action: openZova).buttonStyle(.borderedProminent).disabled(busy)
                    Text("To repeat this isolated check, close and reopen Zova. Your existing Zova session is preserved.").font(.footnote)
                }.padding()
            }.navigationTitle("TestFlight purchase checks")
        }.preferredColorScheme(.dark)
    }

    @MainActor private func observed(_ answer: String) {
        confirmation = answer
        record("Tester observed Apple confirmation: \(answer)", product: completedProductID)
    }

    @MainActor private func installationCheck(refresh: Bool) {
        busy = true
        Task { @MainActor in
            let result = await PurchaseInstallationCheck.read(refresh: refresh)
            installation = result.summary + (result.codes.isEmpty ? "" : "\n" + result.codes.joined(separator: " -> "))
            record("\(refresh ? "Refresh" : "Read") installation: \(installation)")
            busy = false
        }
    }

    @MainActor private func record(_ message: String, product: String? = nil, codes: [String] = []) {
        let now = Date()
        let formatter = ISO8601DateFormatter()
        let elapsed = startedUptime.map { String(format: "%.2f", ProcessInfo.processInfo.systemUptime - $0) } ?? "not started"
        let entry = """
        Time UTC: \(formatter.string(from: now))
        Product: \(product ?? "not selected for this check")
        Purchase started UTC: \(started.map { formatter.string(from: $0) } ?? "not started")
        Seconds since purchase started: \(elapsed)
        Result: \(message)
        Errors: \(codes.isEmpty ? "none returned" : codes.joined(separator: " -> "))
        """
        var history = savedHistory.data(using: .utf8).flatMap { try? JSONDecoder().decode(PurchaseCheckHistory.self, from: $0) } ?? PurchaseCheckHistory()
        history.append(entry, key: entry)
        if let data = try? JSONEncoder().encode(history), let text = String(data: data, encoding: .utf8) {
            savedHistory = text
        }
        savedReport = """
        Zova isolated Apple test
        App: \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown") (\(Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unknown"))
        OS: \(ProcessInfo.processInfo.operatingSystemVersionString)
        Purchases allowed: \(AppStore.canMakePayments)
        Path: ProductView(id:), no purchase options, no Zova session/recovery
        \(history.report)
        """
    }
}
