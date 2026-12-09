import StoreKit
import SwiftUI

struct MembershipRoot: View {
    @ObservedObject var session: NativeProductSession
    @ObservedObject var store: ProductStore
    @State private var deleting = false

    var body: some View {
        let info = store.account["billing"]
        Group {
            if info["required"].bool && !info["active"].bool {
                PaidPlanChooser(store: store, signOut: {
                    Task { await session.logout() }
                }, deleteAccount: { deleting = true }).sheet(isPresented: $deleting) {
                    NativeDeletionView(session: session).environmentObject(store)
                }
            } else {
                NativeProductTabs(session: session).environmentObject(store)
                    .safeAreaInset(edge: .top) {
                        if info["status"].string == "trialing" {
                            let end = Date(timeIntervalSince1970: Double(info["expires"].int))
                            if end.timeIntervalSinceNow > 0 && end.timeIntervalSinceNow <= 48 * 3600 {
                                Text(info["renewing"].bool ? "Your trial renews on \(end.formatted(date: .abbreviated, time: .omitted)). Manage it in Account." : "Your trial ends on \(end.formatted(date: .abbreviated, time: .omitted)). Renewal is off.").font(.callout)
                            }
                        }
                    }
            }
        }
        .task(id: info["account_token"].string) {
            guard let purchases = store.applePurchases else { return }
            await PurchaseRecovery.run(listen: {
                for await result in Transaction.updates {
                    if Task.isCancelled { return }
                    try? await purchases.reconcile(result)
                }
            }, catchUp: {
                if !info["active"].bool {
                    _ = try? await purchases.restoreCurrentAccount()
                }
                for await result in Transaction.unfinished {
                    if Task.isCancelled { return }
                    try? await purchases.reconcile(result)
                }
            })
        }
        .task(id: info["expires"].int) {
            guard info["required"].bool && info["active"].bool else { return }
            let delay = max(0, Double(info["expires"].int) - Date().timeIntervalSince1970)
            do {
                try await Task.sleep(for: .seconds(delay + 1))
                try await store.reloadAccount()
            } catch {
                if !Task.isCancelled { store.expireLocalAccess() }
            }
        }
    }
}

extension ProductStore {
    func expireLocalAccess() {
        guard case .object(var snapshot) = account, case .object(var info) = snapshot["billing"] else { return }
        info["active"] = .bool(false)
        snapshot["billing"] = .object(info)
        account = .object(snapshot)
    }
    var applePurchases: AppleSubscriptions? {
        guard account["billing"]["native_purchases"].bool,
              let token = UUID(uuidString: account["billing"]["account_token"].string) else { return nil }
        return AppleSubscriptions(accountToken: token) { signed in
            _ = try await self.request("/api/native/subscription/transaction", method: "POST",
                                       body: .object(["transaction": .string(signed)]))
            try await self.start()
        }
    }
}

struct PaidPlanChooser: View {
    @Environment(\.purchase) private var purchase
    @Environment(\.scenePhase) private var scenePhase
    @ObservedObject var store: ProductStore
    var signOut: (() -> Void)?
    var deleteAccount: (() -> Void)? = nil
    @State private var annual = true
    @StateObject private var catalogue = PurchaseCatalogue()
    private var products: [Product] { catalogue.products }
    private var eligible: Set<String> { catalogue.eligible }
    @State private var busy = false
    @State private var message = ""
    @State private var showingResult = false
    @State private var purchaseStage: AppleSubscriptions.Stage = .products
    @State private var supportDetails: String?
    @State private var showingSupport = false
    @State private var showingChecks = false

    private var checksEnabled: Bool {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("--fixture-storekit-checks") { return true }
        #endif
        return PurchaseInstallationCheck.enabled(server: store.api.configuration.base)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
              VStack(alignment: .leading, spacing: 24) {
                HStack(spacing: 10) {
                    Image("ZovaMark").resizable().scaledToFit().frame(width: 36, height: 36)
                    Text("Zova").font(.title.bold())
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text("Choose your plan").font(.largeTitle.bold()).accessibilityAddTraits(.isHeader)
                    Text("Your AI social manager.").foregroundStyle(.secondary)
                }
                Picker("Billing interval", selection: $annual) {
                    Text("Annual").tag(true)
                    Text("Monthly").tag(false)
                }.pickerStyle(.segmented)
                ForEach(products.filter { $0.id.hasSuffix(annual ? ".annual" : ".monthly") }, id: \.id) { product in
                    let offerRevision = catalogue.offerRevision
                    let unit = annual ? "year" : "month"
                    let trial = eligible.contains(product.id)
                    VStack(alignment: .leading, spacing: 14) {
                        Text(product.id.contains(".premium.") ? "Premium" : "Basic").font(.title2.bold())
                        Text(product.id.contains(".premium.") ? "Two brands. Up to 250 posts a month." : "One brand. Up to 100 posts a month.").foregroundStyle(.secondary)
                        Text("\(product.displayPrice) / \(unit)").font(.title.bold())
                        Text(trial ? "7 days free, then \(product.displayPrice)/\(unit). Auto-renews until cancelled."
                                   : "Auto-renews at \(product.displayPrice)/\(unit) until cancelled.")
                            .font(.footnote).foregroundStyle(.secondary)
                        Button(trial ? "Start 7-day free trial" : "Subscribe") {
                            run(product: product, revision: offerRevision) {
                                guard let purchases = store.applePurchases else { throw ZovaFailure.invalidResponse }
                                switch try await purchases.purchase(product, onStage: { purchaseStage = $0 }, using: { product, options in
                                    try await purchase(product, options: options)
                                }) {
                                case .delivered: message = store.account["billing"]["active"].bool ? "Subscription confirmed." : "Apple returned a transaction. Zova has not confirmed active access. Use Restore purchases to check again."
                                case .pending: message = "Apple is processing your purchase."
                                case .cancelled: message = "Apple’s purchase flow closed without confirming a purchase. If no confirmation appeared, open Purchase support details below."
                                }
                            }
                        }.buttonStyle(ZovaPrimary()).disabled(busy || !catalogue.canPurchase || store.applePurchases == nil)
                    }.padding(20).frame(maxWidth: .infinity, alignment: .leading)
                        .background(.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 22))
                        .overlay(RoundedRectangle(cornerRadius: 22).stroke(ZovaDesign.violet.opacity(0.25)))
                }
                if busy { ProgressView("Please wait…").tint(ZovaDesign.violet) }
                if catalogue.loading { ProgressView("Refreshing Apple plans…") }
                if !catalogue.message.isEmpty { Text(catalogue.message) }
                if !message.isEmpty && !showingResult { Text(message).accessibilityAddTraits(.updatesFrequently) }
                VStack(alignment: .leading, spacing: 4) {
                Button("Restore purchases") {
                    run {
                        guard let purchases = store.applePurchases else { throw ZovaFailure.invalidResponse }
                        try await purchases.restore(onStage: { purchaseStage = $0 })
                        purchaseStage = .accountRefresh
                        try await store.reloadAccount()
                        message = store.account["billing"]["active"].bool ? "Access restored." : "No active subscription found."
                    }
                }.disabled(busy || store.applePurchases == nil)
                Link("Manage Apple subscription", destination: URL(string: "https://apps.apple.com/account/subscriptions")!)
                Button("Refresh plans") { catalogue.invalidate() }.disabled(busy || catalogue.operating)
                }.tint(ZovaDesign.violet)
                    .frame(maxWidth: .infinity, alignment: .leading)
                NativeAdaptiveRow {
                    Link("Terms", destination: URL(string: "https://zova-social.com/terms-of-service")!)
                    Link("Privacy", destination: URL(string: "https://zova-social.com/privacy-policy")!)
                }.font(.footnote)
                Link("Contact support", destination: URL(string: "mailto:support@zova-social.com")!)
                if supportDetails != nil {
                    Button("Purchase support details") { showingSupport = true }
                }
                if checksEnabled, store.applePurchases != nil {
                    Button("Purchase checks") { showingChecks = true }.disabled(busy || products.isEmpty)
                }
                if signOut != nil || deleteAccount != nil {
                    Divider()
                    VStack(alignment: .leading, spacing: 8) {
                        if let signOut { Button("Sign out", action: signOut).disabled(busy) }
                        if let deleteAccount {
                            Button("Delete account", role: .destructive, action: deleteAccount)
                                .disabled(busy).accessibilityIdentifier("membership-delete-account")
                        }
                    }
                }
              }.padding(24).frame(maxWidth: 560).frame(maxWidth: .infinity)
                .buttonStyle(MembershipLinkStyle())
            }.background(ZovaDesign.dark).foregroundStyle(.white).tint(ZovaDesign.violet)
                .preferredColorScheme(.dark)
                .navigationTitle("Your subscription").navigationBarTitleDisplayMode(.inline)
        }.task {
            guard let purchases = store.applePurchases else {
                message = "Purchases are temporarily unavailable. Please try again."
                return
            }
            catalogue.configure { try await purchases.products() }
            catalogue.storefrontChanged(country: await Storefront.current?.countryCode)
            defer { catalogue.stop() }
            for await storefront in Storefront.updates {
                if Task.isCancelled { return }
                catalogue.storefrontChanged(country: storefront.countryCode)
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { catalogue.invalidate() }
        }
        .sheet(isPresented: $showingChecks) {
            if let purchases = store.applePurchases {
                PurchaseChecksView(purchases: purchases, catalogue: catalogue, previousReport: supportDetails)
            }
        }
        .alert("Subscription status", isPresented: $showingResult) {
            Button("OK", role: .cancel) {}
        } message: { Text(message) }
        .sheet(isPresented: $showingSupport) {
            NavigationStack {
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        Text("These details stay on your phone unless you share them. They contain no account details or payment receipts.")
                        Text(supportDetails ?? "No purchase attempt recorded.")
                            .font(.footnote.monospaced()).textSelection(.enabled)
                        if let supportDetails {
                            ShareLink("Share support details", item: supportDetails)
                        }
                    }.padding()
                }.navigationTitle("Purchase support")
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { showingSupport = false } } }
            }.preferredColorScheme(.dark)
        }
    }

    private func run(product: Product? = nil, revision: Int? = nil, _ work: @escaping @MainActor () async throws -> Void) {
        guard !busy, catalogue.begin(requireCatalogue: product != nil, revision: revision) else { return }
        busy = true
        message = ""
        supportDetails = nil
        purchaseStage = .products
        Task { @MainActor in
            defer { busy = false; catalogue.end() }
            var failure: Error?
            do { try await work() } catch {
                failure = error
                if PurchaseSupportDetails.errorCodes(error).contains(where: { $0.hasPrefix("SKInternalErrorDomain:") }) {
                    message = "Apple’s purchase service could not complete the request. Open Purchase support details below to help us investigate."
                } else { message = error.localizedDescription }
            }
            supportDetails = PurchaseSupportDetails.report(
                stage: purchaseStage, error: failure, productID: product?.id,
                currency: product?.priceFormatStyle.currencyCode ?? Set(products.map { $0.priceFormatStyle.currencyCode }).sorted().joined(separator: ","),
                storefront: catalogue.country,
                canMakePayments: AppStore.canMakePayments,
                version: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown",
                build: Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unknown",
                os: ProcessInfo.processInfo.operatingSystemVersionString,
                presentation: product == nil ? "Restore purchases" : "Zova purchase button")
            showingResult = !message.isEmpty
        }
    }
}

private struct MembershipLinkStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.frame(minHeight: 44)
            .foregroundStyle(configuration.role == .destructive ? Color.red : ZovaDesign.violet)
            .opacity(configuration.isPressed ? 0.6 : 1)
    }
}
