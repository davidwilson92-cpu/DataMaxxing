import StoreKit
import StoreKitTest
import SwiftUI
import XCTest
@testable import Zova

final class SubscriptionReviewTests: XCTestCase {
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
