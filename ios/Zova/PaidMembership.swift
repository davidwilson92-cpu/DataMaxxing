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
                PaidPlanChooser(store: store) {
                    Task { await session.logout() }
                }.safeAreaInset(edge: .bottom) {
                    Button("Delete account") { deleting = true }
                }.sheet(isPresented: $deleting) {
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
            if !info["active"].bool {
                // A finished purchase can still grant access after reinstall or sign-in.
                _ = try? await purchases.restoreCurrentAccount()
            }
            for await result in Transaction.unfinished {
                if Task.isCancelled { return }
                try? await purchases.reconcile(result)
            }
            for await result in Transaction.updates {
                if Task.isCancelled { return }
                try? await purchases.reconcile(result)
            }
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
    @ObservedObject var store: ProductStore
    var signOut: (() -> Void)?
    @State private var annual = true
    @State private var products: [Product] = []
    @State private var eligible: Set<String> = []
    @State private var busy = false
    @State private var message = ""
    @State private var showingResult = false

    var body: some View {
        NavigationStack {
            List {
                Picker("Billing interval", selection: $annual) {
                    Text("Annual").tag(true)
                    Text("Monthly").tag(false)
                }.pickerStyle(.segmented)
                ForEach(products.filter { $0.id.hasSuffix(annual ? ".annual" : ".monthly") }, id: \.id) { product in
                    let unit = annual ? "year" : "month"
                    let trial = eligible.contains(product.id)
                    VStack(alignment: .leading, spacing: 10) {
                        Text(product.displayName).font(.headline)
                        Text(product.description)
                        Text("\(product.displayPrice) per \(unit)").font(.title3.bold())
                        Text(trial ? "After your 7-day trial, this plan renews at \(product.displayPrice) per \(unit) until cancelled."
                                   : "Renews at \(product.displayPrice) per \(unit) until cancelled.")
                        Button(trial ? "Start 7-day free trial" : "Subscribe") {
                            run {
                                guard let purchases = store.applePurchases else { throw ZovaFailure.invalidResponse }
                                switch try await purchases.purchase(product, using: { product, options in
                                    try await purchase(product, options: options)
                                }) {
                                case .delivered: message = store.account["billing"]["active"].bool ? "Subscription confirmed." : "Apple returned a transaction. Zova has not confirmed active access. Use Restore purchases to check again."
                                case .pending: message = "Apple is processing your purchase."
                                case .cancelled: message = "Apple’s purchase flow closed without completing. If no confirmation sheet appeared, try again."
                                }
                            }
                        }.disabled(busy || store.applePurchases == nil)
                    }.padding(.vertical, 6)
                }
                if !message.isEmpty { Text(message).accessibilityAddTraits(.updatesFrequently) }
                Button("Refresh plans") { run { try await load() } }.disabled(busy)
                Button("Restore purchases") {
                    run {
                        guard let purchases = store.applePurchases else { throw ZovaFailure.invalidResponse }
                        try await purchases.restore()
                        try await store.reloadAccount()
                        message = store.account["billing"]["active"].bool ? "Access restored." : "No active subscription found."
                    }
                }.disabled(busy || store.applePurchases == nil)
                Link("Manage Apple subscription", destination: URL(string: "https://apps.apple.com/account/subscriptions")!)
                Link("Terms of use", destination: URL(string: "https://zova-social.com/terms-of-service")!)
                Link("Privacy policy", destination: URL(string: "https://zova-social.com/privacy-policy")!)
                Link("Contact support", destination: URL(string: "mailto:support@zova-social.com")!)
                if let signOut { Button("Sign out", action: signOut) }
            }.navigationTitle("Your subscription")
        }.task { do { try await load() } catch { message = error.localizedDescription } }
        .alert("Subscription status", isPresented: $showingResult) {
            Button("OK", role: .cancel) {}
        } message: { Text(message) }
    }

    private func load() async throws {
        guard let purchases = store.applePurchases else {
            message = "Purchases are temporarily unavailable. Please try again."
            return
        }
        products = try await purchases.products()
        eligible.removeAll()
        for product in products {
            if let subscription = product.subscription, let offer = subscription.introductoryOffer,
               offer.paymentMode == .freeTrial, offer.periodCount == 1,
               (offer.period.unit == .week && offer.period.value == 1 || offer.period.unit == .day && offer.period.value == 7),
               await subscription.isEligibleForIntroOffer {
                eligible.insert(product.id)
            }
        }
        message = products.count == AppleSubscriptions.productIDs.count ? "" : "Some plans are currently unavailable."
    }

    private func run(_ work: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        message = ""
        Task { @MainActor in
            defer { busy = false }
            do { try await work() } catch {
                let issue = error as NSError
                if issue.domain == "SKInternalErrorDomain" {
                    message = "Apple’s purchase service returned error \(issue.code). Zova could not confirm an active plan. You can retry Restore purchases later."
                } else { message = error.localizedDescription }
            }
            showingResult = !message.isEmpty
        }
    }
}
