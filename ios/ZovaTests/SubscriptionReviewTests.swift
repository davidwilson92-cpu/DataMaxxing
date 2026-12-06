import StoreKit
import StoreKitTest
import SwiftUI
import XCTest
@testable import Zova

final class SubscriptionReviewTests: XCTestCase {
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
        struct DeliveryOffline: Error {}
        let offline = AppleSubscriptions(accountToken: owner) { _ in throw DeliveryOffline() }
        do {
            _ = try await offline.purchase(product)
            XCTFail("Delivery must fail until Zova accepts the transaction")
        } catch is DeliveryOffline {}

        let other = AppleSubscriptions(accountToken: UUID()) { _ in XCTFail("Wrong account received purchase") }
        do {
            try await other.restore()
            XCTFail("Restore must preserve ownership")
        } catch AppleSubscriptions.PurchaseError.differentAccount {}

        var received = false
        let original = AppleSubscriptions(accountToken: owner) { signed in
            XCTAssertFalse(signed.isEmpty)
            received = true
        }
        try await original.restore()
        XCTAssertTrue(received)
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
