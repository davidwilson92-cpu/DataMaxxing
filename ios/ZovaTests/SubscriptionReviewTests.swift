import StoreKit
import StoreKitTest
import SwiftUI
import XCTest
@testable import Zova

final class SubscriptionReviewTests: XCTestCase {
    @MainActor
    func testUnboundTransactionCannotGrantAccessOrBeFinished() async throws {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "ZovaPlans", withExtension: "storekit"))
        let session = try SKTestSession(contentsOf: url)
        session.resetToDefaultState(); session.clearTransactions(); session.disableDialogs = true
        defer { session.clearTransactions() }
        let products = try await Product.products(for: [AppleSubscriptions.productIDs[0]])
        let product = try XCTUnwrap(products.first)
        _ = try await product.purchase()
        var unfinished: VerificationResult<StoreKit.Transaction>?
        for await pending in StoreKit.Transaction.unfinished { unfinished = pending; break }
        let retained = try XCTUnwrap(unfinished)
        let bound = AppleSubscriptions(accountToken: UUID()) { _ in XCTFail("Unbound probe must never grant access") }
        do {
            try await bound.reconcile(retained)
            XCTFail("Normal purchase recovery must reject an unbound diagnostic transaction")
        } catch AppleSubscriptions.PurchaseError.differentAccount { }
    }

    @MainActor
    func testCaptureBrandedMembershipChooser() async throws {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "ZovaPlans", withExtension: "storekit"))
        let session = try SKTestSession(contentsOf: url)
        session.resetToDefaultState()
        session.clearTransactions()
        session.storefront = "GBR"
        session.locale = Locale(identifier: "en_GB")
        defer { session.clearTransactions() }
        let store = ProductStore(api: NativeAPI(configuration: .bundled))
        store.account = .object(["billing": .object([
            "required": .bool(true), "active": .bool(false), "native_purchases": .bool(true),
            "account_token": .string(UUID().uuidString)])])
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        defer { window.isHidden = true }
        window.rootViewController = UIHostingController(rootView: PaidPlanChooser(store: store, signOut: {}, deleteAccount: {}))
        window.makeKeyAndVisible()
        try await Task.sleep(for: .seconds(5))
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
        let image = renderer.image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
        let attachment = XCTAttachment(data: try XCTUnwrap(image.pngData()), uniformTypeIdentifier: "public.png")
        attachment.name = "Zova branded subscription chooser.png"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @MainActor
    func testPurchaseDeliveryFailureThenRestoreForOriginalAccount() async throws {
        let bundle = Bundle(for: Self.self)
        let url = try XCTUnwrap(bundle.url(forResource: "ZovaPlans", withExtension: "storekit"))
        let session = try SKTestSession(contentsOf: url)
        session.resetToDefaultState()
        session.clearTransactions()
        session.disableDialogs = true
        defer { session.clearTransactions() }

        let owner = UUID()
        let products = try await Product.products(for: [AppleSubscriptions.productIDs[0]])
        let product = try XCTUnwrap(products.first)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        defer { window.isHidden = true }
        let ready = expectation(description: "Visible SwiftUI purchase action")
        var action: PurchaseAction?
        window.rootViewController = UIHostingController(rootView: PurchaseActionHost { value in
            guard action == nil else { return }
            action = value
            ready.fulfill()
        })
        window.makeKeyAndVisible()
        await fulfillment(of: [ready], timeout: 5)
        let purchase = try XCTUnwrap(action)
        struct DeliveryOffline: Error {}
        let offline = AppleSubscriptions(accountToken: owner) { _ in throw DeliveryOffline() }
        var failedStage: AppleSubscriptions.Stage?
        do {
            _ = try await offline.purchase(product, onStage: { failedStage = $0 }, using: { product, options in
                try await purchase(product, options: options)
            })
            XCTFail("Delivery must fail until Zova accepts the transaction")
        } catch is DeliveryOffline {}
        XCTAssertEqual(failedStage, .delivery)

        let other = AppleSubscriptions(accountToken: UUID()) { _ in XCTFail("Wrong account received purchase") }
        do {
            try await other.restore()
            XCTFail("Restore must preserve ownership")
        } catch AppleSubscriptions.PurchaseError.differentAccount {}

        // Cancellation after server acceptance must leave the transaction
        // unfinished so a later signed-in recovery can safely reconcile it.
        var pendingResult: VerificationResult<StoreKit.Transaction>?
        for await result in StoreKit.Transaction.unfinished { pendingResult = result; break }
        let stillPending = try XCTUnwrap(pendingResult)
        let deliveryStarted = expectation(description: "Delivery started")
        var resumeDelivery: CheckedContinuation<Void, Never>?
        let interruptedPurchases = AppleSubscriptions(accountToken: owner) { _ in
            await withCheckedContinuation { continuation in
                resumeDelivery = continuation
                deliveryStarted.fulfill()
            }
        }
        let interrupted = Task { try await interruptedPurchases.reconcile(stillPending) }
        await fulfillment(of: [deliveryStarted], timeout: 5)
        interrupted.cancel()
        resumeDelivery?.resume()
        do { try await interrupted.value; XCTFail("Cancelled reconciliation must not finish") }
        catch is CancellationError { }
        var remainsUnfinished = false
        for await _ in StoreKit.Transaction.unfinished { remainsUnfinished = true; break }
        XCTAssertTrue(remainsUnfinished)

        var received = false
        let original = AppleSubscriptions(accountToken: owner) { signed in
            XCTAssertFalse(signed.isEmpty)
            received = true
        }
        try await original.restore()
        XCTAssertTrue(received)
    }

    @MainActor
    func testPresentationCancellationPendingAndFailureDoNotDeliverAccess() async throws {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "ZovaPlans", withExtension: "storekit"))
        let session = try SKTestSession(contentsOf: url)
        session.resetToDefaultState()
        session.clearTransactions()
        defer { session.clearTransactions() }
        let products = try await Product.products(for: [AppleSubscriptions.productIDs[0]])
        let product = try XCTUnwrap(products.first)
        let purchases = AppleSubscriptions(accountToken: UUID()) { _ in
            XCTFail("An incomplete purchase must not deliver access")
        }
        var presentations = 0
        var stage: AppleSubscriptions.Stage?
        let cancelled = try await purchases.purchase(product, onStage: { stage = $0 }, using: { selected, options in
            presentations += 1
            XCTAssertEqual(selected.id, product.id)
            XCTAssertEqual(options.count, 1)
            return .userCancelled
        })
        guard case .cancelled = cancelled else { return XCTFail("Expected cancelled") }
        XCTAssertEqual(presentations, 1)
        XCTAssertEqual(stage, .cancelled)
        let pending = try await purchases.purchase(product, using: { _, _ in .pending })
        guard case .pending = pending else { return XCTFail("Expected pending") }
        struct PresentationFailure: Error {}
        do {
            _ = try await purchases.purchase(product, onStage: { stage = $0 }, using: { _, _ in throw PresentationFailure() })
            XCTFail("Presentation failures must remain errors, not cancellations")
        } catch is PresentationFailure {}
        XCTAssertEqual(stage, .purchasePresentation)
    }

    @MainActor
    func testRestoreSyncFailureKeepsUnderlyingErrorAndStage() async throws {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "ZovaPlans", withExtension: "storekit"))
        let session = try SKTestSession(contentsOf: url)
        session.resetToDefaultState()
        session.clearTransactions()
        defer { session.clearTransactions() }
        // The preceding delivery test creates a subscription. SKTestSession
        // can clear its history before the entitlement sequence reflects it.
        // This test needs an empty store in order to reach the injected sync.
        let deadline = ContinuousClock.now + .seconds(10)
        while true {
            var pending = false
            for await _ in StoreKit.Transaction.currentEntitlements {
                pending = true
                break
            }
            if !pending { break }
            guard ContinuousClock.now < deadline else {
                return XCTFail("StoreKit test session still has entitlements after clearing transactions")
            }
            try await Task.sleep(for: .milliseconds(100))
        }
        let purchases = AppleSubscriptions(accountToken: UUID()) { _ in
            XCTFail("A failed sync must not deliver access")
        }
        var stages: [AppleSubscriptions.Stage] = []
        let original = NSError(domain: "SKInternalErrorDomain", code: 21)
        do {
            try await purchases.restore(onStage: { stages.append($0) }, sync: { throw original })
            XCTFail("Sync failure must propagate")
        } catch {
            XCTAssertTrue((error as NSError) === original)
        }
        XCTAssertEqual(stages, [.currentEntitlements, .storeSync])
    }

    @MainActor
    func testCaptureFourPlans() async throws {
        let bundle = Bundle(for: SubscriptionReviewTests.self)
        let url = try XCTUnwrap(bundle.url(forResource: "ZovaPlans", withExtension: "storekit"))
        let session = try SKTestSession(contentsOf: url)
        session.resetToDefaultState()
        session.clearTransactions()
        session.storefront = "GBR"
        session.locale = Locale(identifier: "en_GB")
        let products = try await Product.products(for: AppleSubscriptions.productIDs)
        XCTAssertEqual(Set(products.map(\.id)), Set(AppleSubscriptions.productIDs))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        defer { window.isHidden = true }
        for id in AppleSubscriptions.productIDs {
            let product = try XCTUnwrap(products.first { $0.id == id })
            XCTAssertEqual(product.priceFormatStyle.currencyCode, "GBP")
            XCTAssertEqual(product.subscription?.introductoryOffer?.paymentMode, .freeTrial)
            let content = NavigationStack { NativePlanDetail(product: product) }
            let host = UIHostingController(rootView: content)
            window.rootViewController = host
            window.makeKeyAndVisible()
            host.view.layoutIfNeeded()
            try await Task.sleep(for: .seconds(5))
            let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
            var complete = false
            let image = renderer.image { _ in
                complete = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
            }
            XCTAssertTrue(complete)
            let screenshot = XCTAttachment(data: try XCTUnwrap(image.pngData()), uniformTypeIdentifier: "public.png")
            screenshot.name = id + ".png"
            screenshot.lifetime = .keepAlways
            add(screenshot)
        }
    }
}

private struct PurchaseActionHost: View {
    @Environment(\.purchase) private var purchase
    let ready: (PurchaseAction) -> Void

    var body: some View {
        Color.clear.onAppear { ready(purchase) }
    }
}
