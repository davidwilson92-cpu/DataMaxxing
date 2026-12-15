import StoreKit
import SwiftUI

struct MembershipRoot: View {
    @Environment(\.scenePhase) private var scenePhase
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
        // Authentication can expire while the paywall is the only screen.
        .onChange(of: store.signedOut) { _, value in
            if value { Task { await session.reauthenticate() } }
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
                try await Task.sleep(for: .seconds(delay))
                try Task.checkCancellation()
                guard store.account["billing"]["expires"] == info["expires"] else { return }
                // Never extend an old grant while the renewal request is in flight.
                store.expireLocalAccess()
                try await store.reloadAccount()
            } catch ZovaFailure.signInRequired { store.handle(ZovaFailure.signInRequired) }
            catch { /* Keep expired access closed until a fresh verification. */ }
        }
        .task(id: scenePhase) {
            guard scenePhase == .active, store.applePurchases != nil else { return }
            do {
                try await store.refreshSubscription()
            } catch ZovaFailure.signInRequired { store.handle(ZovaFailure.signInRequired) }
            catch { /* Retain verified access only until its existing expiry. */ }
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
        return AppleSubscriptions(accountToken: token) { [weak self] signed in
            try Task.checkCancellation()
            // A StoreKit callback may outlive the flow that requested it.
            guard let self, self.account["billing"]["native_purchases"].bool,
                  UUID(uuidString: self.account["billing"]["account_token"].string) == token else {
                throw AppleSubscriptions.PurchaseError.differentAccount
            }
            _ = try await self.request("/api/native/subscription/transaction", method: "POST",
                                       body: .object(["transaction": .string(signed)]))
            // Renewals must not reopen a saved draft over the current edit.
            if self.account["billing"]["active"].bool || self.dirty || self.draft.id != nil {
                try await self.reloadAccount()
            } else {
                try await self.start()
            }
        }
    }
}

/// Determines which actions to present. Only the server can grant access.
enum PlanActions: Equatable {
    case manageApple, subscribe, temporary, web, recover

    init(_ billing: JSONValue, now: Date = Date()) {
        let provider = billing["provider"].string
        if provider == "qa-grant" || billing["status"].string == "temporary_access" {
            self = .temporary
        } else if provider == "stripe" {
            self = .web
        } else if billing["active"].bool {
            let product = billing["product_id"].string
            let tier = billing["tier"].string
            guard provider == "apple",
                  ["active", "trialing"].contains(billing["status"].string),
                  ["active", "grace_period"].contains(billing["billing_state"].string),
                  AppleSubscriptions.productIDs.contains(product),
                  ["basic", "premium"].contains(tier),
                  product.contains(".\(tier)."),
                  Double(billing["expires"].int) > now.timeIntervalSince1970 else {
                self = .recover
                return
            }
            self = .manageApple
        } else if billing["active"] == .bool(false), provider.isEmpty,
                  billing["status"].string != "billing_retry", !billing["purchase_pending"].bool {
            self = .subscribe
        } else {
            self = .recover
        }
    }

    var showsPrices: Bool { self == .subscribe || self == .manageApple }

    static func changeTitle(for target: String, billing: JSONValue, now: Date = Date()) -> String? {
        guard PlanActions(billing, now: now) == .manageApple,
              !billing["purchase_pending"].bool,
              billing["billing_state"].string == "active",
              AppleSubscriptions.productIDs.contains(target),
              target != billing["product_id"].string,
              target != billing["next_product_id"].string else { return nil }
        if billing["tier"].string == "basic" && target.contains(".premium.") { return "Upgrade to Premium" }
        if billing["tier"].string == "premium" && target.contains(".basic.") { return "Switch to Basic" }
        return target.hasSuffix(".annual") ? "Switch to annual billing" : "Switch to monthly billing"
    }
}

struct PaidPlanChooser: View {
    @State private var support = false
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
    @State private var showingManagement = false

    private var billing: JSONValue { store.account["billing"] }
    private var actions: PlanActions { PlanActions(billing) }
    private func planName(_ id: String) -> String {
        let tier = id.contains(".premium.") ? "Premium" : "Basic"
        return tier + (id.hasSuffix(".annual") ? " · Annual" : " · Monthly")
    }
    @MainActor private func refreshSubscription() async throws {
        try await store.refreshSubscription()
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
                    Text(billing["active"].bool ? "Your plan" : "Choose your plan").font(.largeTitle.bold()).accessibilityAddTraits(.isHeader)
                    if !billing["active"].bool { Text("Your AI social manager.").foregroundStyle(.secondary) }
                }
                if billing["active"].bool {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Current plan: " + (actions == .manageApple ? planName(billing["product_id"].string) : billing["tier"].string.capitalized)).font(.headline)
                        if actions == .web {
                            Text("Manage your subscription in Zova Billing on the web.")
                        } else if actions == .temporary {
                            Text("Temporary Premium access through " + membershipDate(billing["expires"].int) + ". No payment or renewal.")
                        } else if actions == .manageApple {
                            Text(billing["renewing"].bool ? "Renews on " + membershipDate(billing["renewal_at"].int > 0 ? billing["renewal_at"].int : billing["expires"].int) : "Renewal is off. Access ends on " + membershipDate(billing["expires"].int))
                            if !billing["next_product_id"].string.isEmpty {
                                Text("Scheduled: " + planName(billing["next_product_id"].string) + " from " + membershipDate(billing["renewal_at"].int))
                            }
                            if billing["status"].string == "trialing" {
                                Text("Changing plans can end your free trial. Check Apple’s price and start date before confirming.")
                                    .font(.footnote).fixedSize(horizontal: false, vertical: true)
                            }
                            Button("Manage subscription") { openManagement() }
                            .buttonStyle(ZovaPrimary()).disabled(busy)
                            .accessibilityHint("Opens Apple to change your plan or cancel renewal.")
                        }
                    }.font(.callout)
                }
                if billing["purchase_pending"].bool {
                    Text("An Apple purchase is pending. Do not start another payment. Use Restore purchases to check for access.")
                }
                if billing["billing_state"].string == "grace_period" || billing["status"].string == "billing_retry" {
                    Text("Apple needs a payment update. Check Payment & Shipping under your name in Settings, then restore purchases.")
                } else if actions == .recover && !billing["purchase_pending"].bool {
                    Text("We couldn’t confirm your plan details. Restore purchases or contact support before starting another payment.")
                }
                if actions.showsPrices { planPrices }
                if busy { ProgressView(actions == .manageApple ? "Checking your subscription with Apple…" : "Please wait…").tint(ZovaDesign.violet) }
                if !message.isEmpty && !showingResult { Text(message).accessibilityAddTraits(.updatesFrequently) }
                if actions != .temporary && actions != .web {
                    VStack(alignment: .leading, spacing: 4) {
                        Button("Restore purchases") {
                            run {
                                guard let purchases = store.applePurchases else { throw ZovaFailure.invalidResponse }
                                try await purchases.restore(onStage: { purchaseStage = $0 })
                                purchaseStage = .accountRefresh
                                try await refreshSubscription()
                                switch actions {
                                case .manageApple: message = "Access restored."
                                case .subscribe: message = "No active subscription found."
                                default: message = "Apple access could not be confirmed. Contact support before starting another payment."
                                }
                            }
                        }.disabled(busy || store.applePurchases == nil)
                        if actions.showsPrices {
                            Button("Refresh plans") { catalogue.refreshIfIdle() }.disabled(busy || catalogue.operating || catalogue.loading)
                        }
                    }.tint(ZovaDesign.violet)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                NativeAdaptiveRow {
                    Link("Terms", destination: URL(string: "https://zova-social.com/terms-of-service")!)
                    Link("Privacy", destination: URL(string: "https://zova-social.com/privacy-policy")!)
                }.font(.footnote)
                Button("Help & support") { support = true }
                    .frame(minHeight: 44).accessibilityIdentifier("plan-support")
                    .sheet(isPresented: $support) { NativeSupportView(store: store, category: "Billing") }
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
        }.task(id: actions.showsPrices) {
            guard actions.showsPrices else { return }
            if actions == .manageApple { annual = billing["product_id"].string.hasSuffix(".annual") }
            guard let purchases = store.applePurchases else {
                message = "Purchases are temporarily unavailable. Please try again."
                return
            }
            catalogue.configure { try await purchases.products() }
            catalogue.invalidate()
            defer { catalogue.stop() }
            for await storefront in Storefront.updates {
                if Task.isCancelled { return }
                catalogue.storefrontChanged(country: storefront.countryCode)
            }
        }
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active else { return }
            if actions.showsPrices { catalogue.refreshIfIdle() }
            if !busy { run { try await refreshSubscription() } }
        }
        .manageSubscriptionsSheet(isPresented: $showingManagement, subscriptionGroupID: AppleSubscriptions.groupID)
        .onChange(of: actions) { _, value in
            if value != .manageApple { showingManagement = false }
        }
        .onChange(of: showingManagement) { _, shown in
            if !shown { run { try await refreshSubscription() } }
        }
        .alert("Subscription status", isPresented: $showingResult) {
            Button("OK", role: .cancel) {}
            Button("Get billing help") { support = true }
        } message: { Text(message) }
    }

    // A switch can only manage the existing group. Never prepare another purchase.
    private func openManagement(for target: String? = nil) {
        guard actions == .manageApple, !busy, !showingManagement else { return }
        if let target {
            guard PlanActions.changeTitle(for: target, billing: billing) != nil,
                  catalogue.canPurchase, products.contains(where: { $0.id == target }) else { return }
        }
        showingManagement = true
    }

    @ViewBuilder private var planPrices: some View {
        Picker("Billing interval", selection: $annual) {
            Text("Annual").tag(true)
            Text("Monthly").tag(false)
        }.pickerStyle(.segmented)
        ForEach(products.filter { $0.id.hasSuffix(annual ? ".annual" : ".monthly") }, id: \.id) { product in
            let offerRevision = catalogue.offerRevision
            let unit = annual ? "year" : "month"
            let trial = eligible.contains(product.id) && !billing["active"].bool
            let current = billing["active"].bool && billing["product_id"].string == product.id
            VStack(alignment: .leading, spacing: 14) {
                Text(product.id.contains(".premium.") ? "Premium" : "Basic").font(.title2.bold()).accessibilityAddTraits(.isHeader)
                Text(product.id.contains(".premium.") ? "Single posts and Campaigns. Two brands. Up to 250 posts a month." : "Single posts only. One brand. Up to 100 posts a month. Campaigns require Premium.").foregroundStyle(.secondary)
                Text("\(product.displayPrice) / \(unit)").font(.title.bold())
                if current {
                    Label("Current plan", systemImage: "checkmark.circle")
                } else if actions == .manageApple && product.id == billing["next_product_id"].string {
                    Label("Scheduled change", systemImage: "calendar")
                } else if let title = PlanActions.changeTitle(for: product.id, billing: billing) {
                    Button(title) { openManagement(for: product.id) }
                        .buttonStyle(ZovaPrimary())
                        .disabled(busy || showingManagement || !catalogue.canPurchase)
                        .accessibilityHint("Opens your existing Apple subscription. Choose the plan in See All Plans.")
                    Text("In Apple’s sheet, choose See All Plans, then " + planName(product.id) + ". Check the price and date before confirming.")
                        .font(.footnote).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                } else if actions == .subscribe {
                    Text(trial ? "7 days free, then \(product.displayPrice)/\(unit). Auto-renews until cancelled."
                               : "Auto-renews at \(product.displayPrice)/\(unit) until cancelled.")
                        .font(.footnote).foregroundStyle(.secondary)
                    Button(trial ? "Start 7-day free trial" : "Subscribe") {
                        guard actions == .subscribe else { return }
                        run(product: product, revision: offerRevision) {
                            guard let purchases = store.applePurchases else { throw ZovaFailure.invalidResponse }
                            // Recover any existing purchase before reserving another checkout.
                            if try await purchases.restoreCurrentAccount(onStage: { purchaseStage = $0 }) {
                                message = actions == .manageApple
                                    ? "Your Apple subscription has been restored. Manage it with Apple to change plans."
                                    : "Apple found a subscription, but Zova couldn’t confirm access. Get billing help before starting another payment."
                                return
                            }
                            let prepared = try await store.request("/api/native/subscription/prepare", method: "POST", body: .object(["product_id": .string(product.id)]))
                            switch try await purchases.purchase(product, onStage: { purchaseStage = $0 }, using: { product, options in
                                try await purchase(product, options: options)
                            }) {
                            case .delivered: message = actions == .manageApple ? "Subscription confirmed." : "Apple returned a transaction. Zova has not confirmed active access. Use Restore purchases to check again."
                            case .pending: try await store.reloadAccount(); message = "Apple is processing your purchase. Do not start another payment."
                            case .cancelled:
                                _ = try await store.request("/api/native/subscription/cancel-intent", method: "POST", body: .object(["intent_revision": prepared["intent_revision"]]))
                                try await store.reloadAccount()
                                message = "Purchase cancelled. Your current access is unchanged."
                            }
                        }
                    }.buttonStyle(ZovaPrimary()).disabled(busy || !catalogue.canPurchase || store.applePurchases == nil)
                }
            }.padding(20).frame(maxWidth: .infinity, alignment: .leading)
                .background(.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 22))
                .overlay(RoundedRectangle(cornerRadius: 22).stroke(ZovaDesign.violet.opacity(0.25)))
        }
        if actions == .manageApple {
            Text("Apple confirms the price and date. Upgrades take effect immediately. Downgrades and changes between monthly and annual billing on the same plan take effect at renewal. Your campaigns stay saved. Using them requires Premium.")
                .font(.footnote).foregroundStyle(.secondary)
            Text("If Apple’s options don’t appear, open iPhone Settings → your name → Subscriptions → Zova Social → See All Plans.")
                .font(.footnote).fixedSize(horizontal: false, vertical: true)
        }
        if catalogue.loading { ProgressView("Refreshing Apple plans…") }
        if !catalogue.loading && !catalogue.stale && catalogue.message.isEmpty {
            Label("Prices are up to date", systemImage: "checkmark.circle").font(.footnote)
        }
        if !catalogue.message.isEmpty { Text(catalogue.message) }
    }

    private func membershipDate(_ timestamp: Int) -> String {
        Date(timeIntervalSince1970: Double(timestamp)).formatted(date: .abbreviated, time: .omitted)
    }

    private func run(product: Product? = nil, revision: Int? = nil, _ work: @escaping @MainActor () async throws -> Void) {
        guard !busy, catalogue.begin(requireCatalogue: product != nil, revision: revision) else { return }
        busy = true
        message = ""
        purchaseStage = .products
        Task { @MainActor in
            defer { busy = false; catalogue.end() }
            do { try await work() }
            catch is CancellationError { return }
            catch ZovaFailure.signInRequired { store.handle(ZovaFailure.signInRequired); return }
            catch { message = Self.customerMessage(for: error, stage: purchaseStage) }
            showingResult = !message.isEmpty
        }
    }

    static func customerMessage(for error: Error, stage: AppleSubscriptions.Stage) -> String {
        if let issue = error as? AppleSubscriptions.PurchaseError { return issue.localizedDescription }
        if let issue = error as? ProductError { return issue.localizedDescription }
        switch stage {
        case .storeSync, .currentEntitlements:
            return "We couldn’t check your Apple subscriptions. Make sure you’re signed in to Media & Purchases, then use Restore purchases."
        case .purchasePresentation, .transactionVerification, .delivery, .finish, .pending:
            return "We couldn’t confirm your purchase. Use Restore purchases before starting another payment."
        default:
            return "We couldn’t update your subscription. Check your connection and try again, or get billing help."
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
