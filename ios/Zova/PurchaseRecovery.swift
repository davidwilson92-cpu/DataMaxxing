import Foundation
import Combine
import StoreKit

/// Start the live listener independently of catch-up: a slow delivery must not
/// prevent a later approval or renewal from reaching the app. Structured children
/// are cancelled together when the signed-in account's view/task disappears.
enum PurchaseRecovery {
    static func run(listen: @escaping @Sendable () async -> Void,
                    catchUp: @escaping @Sendable () async -> Void) async {
        async let listening: Void = listen()
        async let recovering: Void = catchUp()
        _ = await (listening, recovering)
    }
}

/// Serialises catalogue changes with purchase/restore operations. A storefront
/// change invalidates the displayed offer immediately, but does not interrupt a
/// purchase already entrusted to Apple.
@MainActor
final class PurchaseCatalogue: ObservableObject {
    @Published private(set) var products: [StoreKit.Product] = []
    @Published private(set) var eligible: Set<String> = []
    @Published private(set) var country: String?
    @Published private(set) var stale = true
    @Published private(set) var loading = false
    @Published private(set) var operating = false
    @Published private(set) var message = ""
    private var revision = 0
    private var reload: Task<Void, Never>?
    private var loader: (() async throws -> [StoreKit.Product])?
    private var refreshPending = false
    private var watchdog: Task<Void, Never>?
    private let timeout: Duration
    init(timeout: Duration = .seconds(12)) { self.timeout = timeout }
    func refreshIfIdle() {
        guard !loading, !operating else { return }
        invalidate()
    }

    var canPurchase: Bool { !stale && !loading && !operating }
    var offerRevision: Int { revision }
    func waitForRefresh() async { await reload?.value }

    func configure(_ load: @escaping () async throws -> [StoreKit.Product]) { loader = load }

    func storefrontChanged(country: String?) {
        self.country = country
        products = []; eligible = []
        invalidate()
    }

    func invalidate() {
        stale = true
        refreshPending = true
        revision += 1
        watchdog?.cancel()
        reload?.cancel()
        if !operating { scheduleReload() }
    }

    func begin(requireCatalogue: Bool, revision expected: Int? = nil) -> Bool {
        guard !operating, !requireCatalogue || canPurchase, expected == nil || expected == revision else { return false }
        operating = true
        if loading {
            // StoreKit may have accepted a tap before SwiftUI applies disabled.
            // Freeze its product and discard a replacement catalogue in flight.
            revision += 1
            watchdog?.cancel()
            reload?.cancel()
            loading = false
            refreshPending = true
            stale = true
        }
        return true
    }

    func end() {
        operating = false
        if refreshPending { scheduleReload() }
    }

    func stop() {
        revision += 1
        watchdog?.cancel()
        reload?.cancel()
        reload = nil
        loading = false
        stale = true
    }

    private func scheduleReload() {
        guard let loader else { return }
        refreshPending = false
        loading = true
        message = ""
        let expected = revision
        watchdog = Task { @MainActor [weak self, timeout] in
            do { try await Task.sleep(for: timeout) } catch { return }
            guard let self, self.revision == expected, self.loading else { return }
            self.revision += 1
            self.reload?.cancel()
            self.reload = nil
            self.loading = false
            self.stale = true
            self.message = "Apple’s plan check timed out. Refresh plans to check pricing and offers again."
        }
        reload = Task { @MainActor in
            do {
                let plans = try await loader()
                try Task.checkCancellation()
                guard expected == revision else { return }
                products = plans
                eligible = []
                var eligibility: [String: Bool] = [:]
                var trials = Set<String>()
                for product in plans {
                    try Task.checkCancellation()
                    if let subscription = product.subscription, let offer = subscription.introductoryOffer,
                       offer.paymentMode == .freeTrial, offer.periodCount == 1,
                       (offer.period.unit == .week && offer.period.value == 1 || offer.period.unit == .day && offer.period.value == 7) {
                        let group = subscription.subscriptionGroupID
                        if eligibility[group] == nil {
                            eligibility[group] = await subscription.isEligibleForIntroOffer
                        }
                        if eligibility[group] == true { trials.insert(product.id) }
                    }
                }
                try Task.checkCancellation()
                guard expected == revision else { return }
                eligible = trials
                stale = false
                message = plans.count == AppleSubscriptions.productIDs.count ? "" : "Some plans are currently unavailable."
            } catch {
                guard expected == revision, !Task.isCancelled else { return }
                message = "Unable to refresh Apple's plans. Use Refresh plans to try again."
            }
            if expected == revision { watchdog?.cancel(); loading = false }
        }
    }
}

