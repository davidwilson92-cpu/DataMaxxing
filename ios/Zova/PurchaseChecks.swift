import StoreKit
import SwiftUI

/// Explicit checks for the isolated TestFlight deployment. No receipt, signed
/// payload, account token or unique app transaction identifier enters the report.
struct PurchaseInstallationCheck {
    let summary: String
    let canRefresh: Bool

    static func enabled(server: URL) -> Bool {
        server.scheme == "https" && server.host == "zova-social-paid-staging.onrender.com"
    }

    static func read(refresh: Bool = false) async -> Self {
        do {
            let result: VerificationResult<AppTransaction>
            if refresh { result = try await AppTransaction.refresh() }
            else { result = try await AppTransaction.shared }
            switch result {
            case .verified(let app):
                let environment = app.environment == .sandbox ? "Sandbox" : app.environment == .production ? "Production" : "Xcode/other"
                return Self(summary: "Apple installation: verified\nEnvironment: \(environment)\nBundle matches: \(app.bundleID == Bundle.main.bundleIdentifier)\nApp ID matches: \(app.appID.map { String($0 == 6824416979) } ?? "unavailable")", canRefresh: false)
            case .unverified(_, let error):
                return failure(error, status: "unverified")
            }
        } catch { return failure(error, status: "unavailable") }
    }

    static func failure(_ error: Error, status: String) -> Self {
        Self(summary: "Apple installation: \(status)\nErrors: \(PurchaseSupportDetails.errorCodes(error).joined(separator: " -> "))", canRefresh: true)
    }
}

struct PurchaseChecksView: View {
    let purchases: AppleSubscriptions
    let products: [Product]
    let previousReport: String?
    @Environment(\.dismiss) private var dismiss
    @State private var selected = AppleSubscriptions.productIDs[0]
    @State private var installation: PurchaseInstallationCheck?
    @State private var history: [String] = []
    @State private var checkingInstallation = false
    @State private var purchasing = false
    @State private var status = ""

    private var busy: Bool { checkingInstallation || purchasing }

    private var report: String {
        ([previousReport].compactMap { $0 } + history).joined(separator: "\n\n")
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    Text("Check Apple’s connection to this TestFlight installation, then compare its purchase view with Zova’s.")
                    if let installation {
                        Text(installation.summary).font(.footnote.monospaced()).textSelection(.enabled)
                        if installation.canRefresh {
                            Text("Apple could not verify this installation. Refreshing may ask you to sign in to the App Store.").font(.callout)
                            Button("Refresh Apple installation") { Task { await checkInstallation(refresh: true) } }
                                .disabled(busy)
                        }
                    } else { ProgressView("Checking Apple installation…") }
                    Divider()
                    Text("Apple purchase view").font(.title2.bold())
                    Text("Choose one plan. Apple must show its confirmation before a purchase completes.").font(.callout)
                    Picker("Plan", selection: $selected) {
                        ForEach(products, id: \.id) { product in
                            Text(product.displayName).tag(product.id)
                        }
                    }.disabled(busy)
                    if let product = products.first(where: { $0.id == selected }) {
                        ProductView(product, prefersPromotionalIcon: false)
                            .productViewStyle(.large)
                            .inAppPurchaseOptions { _ in
                                await MainActor.run { purchasing = true; status = "Waiting for Apple…" }
                                return [.appAccountToken(purchases.accountToken)]
                            }
                            .onInAppPurchaseCompletion { product, result in
                                await complete(product, result: result)
                            }
                            .disabled(checkingInstallation)
                    }
                    if !status.isEmpty { Text(status).accessibilityIdentifier("purchase-check-status") }
                    Text("Details stay on your phone unless you share them. No account details or payment receipts are included.").font(.footnote)
                    if !report.isEmpty {
                        ShareLink("Share purchase checks", item: report)
                        Text(report).font(.caption.monospaced()).textSelection(.enabled)
                    }
                }.padding()
            }.navigationTitle("Purchase checks")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() }.disabled(busy) } }
                .interactiveDismissDisabled(busy)
        }.preferredColorScheme(.dark)
            .task { await checkInstallation(refresh: false) }
    }

    @MainActor private func checkInstallation(refresh: Bool) async {
        guard !busy else { return }
        checkingInstallation = true
        defer { checkingInstallation = false }
        let check = await PurchaseInstallationCheck.read(refresh: refresh)
        installation = check
        append(await details(stage: refresh ? .appInstallationRefresh : .appInstallation) + "\n" + check.summary)
    }

    @MainActor private func complete(_ product: Product, result: Result<Product.PurchaseResult, Error>) async {
        defer { purchasing = false }
        var stage: AppleSubscriptions.Stage = .nativeProductView
        var failure: Error?
        do {
            switch try await purchases.complete(try result.get(), onStage: { stage = $0 }) {
            case .delivered: status = "Apple transaction delivered to Zova."
            case .pending: status = "Apple is processing the purchase."
            case .cancelled: status = "Apple returned cancellation. No purchase was confirmed."
            }
        } catch {
            failure = error
            status = "The Apple purchase check failed. Share purchase checks so we can compare the results."
        }
        append(await details(stage: stage, error: failure, product: product) + "\nPresentation: Apple ProductView")
    }

    @MainActor private func details(stage: AppleSubscriptions.Stage, error: Error? = nil, product: Product? = nil) async -> String {
        PurchaseSupportDetails.report(stage: stage, error: error, productID: product?.id,
            currency: product?.priceFormatStyle.currencyCode, storefront: await Storefront.current?.countryCode,
            canMakePayments: AppStore.canMakePayments,
            version: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown",
            build: Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unknown",
            os: ProcessInfo.processInfo.operatingSystemVersionString)
    }

    private func append(_ entry: String) { history = Array((history + [entry]).suffix(8)) }
}
