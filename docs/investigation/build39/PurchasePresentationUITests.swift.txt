import XCTest
import StoreKitTest

/// Local StoreKit UI evidence, not proof that Apple's TestFlight service works.
/// Dialogs deliberately remain enabled: a successful result without a visible
/// confirmation sheet would not satisfy these tests.
final class PurchasePresentationUITests: XCTestCase {
    private var session: SKTestSession!
    private var app: XCUIApplication!

    override func setUpWithError() throws {
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .portrait
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "ZovaPlans", withExtension: "storekit"))
        session = try SKTestSession(contentsOf: url)
        session.resetToDefaultState()
        session.clearTransactions()
        session.disableDialogs = false
        session.storefront = "GBR"
        session.locale = Locale(identifier: "en_GB")
        app = XCUIApplication()
        app.launchArguments = ["--native-fixture", "--fixture-membership", "--fixture-storekit-checks"]
        app.launch()
    }

    override func tearDownWithError() throws {
        app?.terminate()
        session?.clearTransactions()
    }

    func testBrandedButtonShowsAppleConfirmationBeforeCancellation() {
        let monthly = app.buttons["Monthly"]
        XCTAssertTrue(monthly.waitForExistence(timeout: 15)); monthly.tap()
        let buy = app.buttons["Start 7-day free trial"].firstMatch
        XCTAssertTrue(buy.waitForExistence(timeout: 15)); buy.tap()
        cancelAppleConfirmation(name: "Branded button - Apple confirmation")
        XCTAssertTrue(app.alerts["Subscription status"].waitForExistence(timeout: 10))
        XCTAssertTrue(session.allTransactions().isEmpty)
    }

    func testAppleProductViewShowsConfirmationBeforeCancellation() {
        let checks = app.buttons["Purchase checks"]
        XCTAssertTrue(checks.waitForExistence(timeout: 15))
        for _ in 0..<8 where !checks.isHittable { app.swipeUp() }
        checks.tap()
        XCTAssertTrue(app.navigationBars["Purchase checks"].waitForExistence(timeout: 8))
        let buy = app.buttons["Product View Offer Button"]
        XCTAssertTrue(buy.waitForExistence(timeout: 15), app.debugDescription)
        for _ in 0..<5 where !buy.isHittable { app.swipeUp() }
        buy.tap()
        cancelAppleConfirmation(name: "Apple ProductView - Apple confirmation")
        let status = app.staticTexts["purchase-check-status"]
        XCTAssertTrue(status.waitForExistence(timeout: 10))
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label CONTAINS %@", "cancellation"), object: status)], timeout: 10), .completed)
        XCTAssertTrue(session.allTransactions().isEmpty)
    }

    func testIsolatedProductViewShowsConfirmationWithoutZovaSession() {
        app.terminate()
        app.launchArguments = ["--isolated-purchase-control"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Apple-only purchase test"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Sign in with Apple"].exists)
        let buy = app.buttons["Product View Offer Button"]
        XCTAssertTrue(buy.waitForExistence(timeout: 20), app.debugDescription)
        for _ in 0..<4 where !buy.isHittable { app.swipeUp() }
        buy.tap()
        cancelAppleConfirmation(name: "Isolated ID-only ProductView - Apple confirmation")
        let status = app.staticTexts["isolated-purchase-status"]
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label CONTAINS %@", "cancellation"), object: status)], timeout: 10), .completed)
        let observed = app.buttons["Yes, it appeared"]
        for _ in 0..<4 where !observed.isHittable { app.swipeUp() }
        observed.tap()
        XCTAssertTrue(session.allTransactions().isEmpty)
        let capture = XCTAttachment(screenshot: app.screenshot())
        capture.name = "Isolated cancellation and tester observation"; capture.lifetime = .keepAlways; add(capture)
    }

    func testInterruptedControlBlocksAnotherPurchaseOnLaunch() {
        app.terminate()
        app.launchArguments = ["--isolated-purchase-control", "-zova.isolatedPurchase.inFlight", "YES"]
        app.launch()
        XCTAssertTrue(app.staticTexts["isolated-purchase-locked"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Product View Offer Button"].exists)
        XCTAssertTrue(app.buttons["Open Zova normally"].exists)
    }

    private func cancelAppleConfirmation(name: String) {
        // Observed on iOS 26.2: the system sheet has a Close button (identifier
        // dismiss), a Subscribe footer and a notice that no charge is made.
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let close = springboard.buttons["dismiss"]
        let shown = close.waitForExistence(timeout: 15)
        let capture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        capture.name = name; capture.lifetime = .keepAlways; add(capture)
        if !shown, app.alerts["Subscription status"].exists {
            app.alerts["Subscription status"].buttons["OK"].tap()
            let details = app.buttons["Purchase support details"]
            for _ in 0..<8 where !details.isHittable { app.swipeUp() }
            if details.isHittable {
                details.tap()
                XCTAssertTrue(app.navigationBars["Purchase support"].waitForExistence(timeout: 5))
                let diagnostic = XCTAttachment(string: app.debugDescription)
                diagnostic.name = "Local StoreKit failure details"; diagnostic.lifetime = .keepAlways; add(diagnostic)
                print(app.debugDescription)
            }
        }
        XCTAssertTrue(shown, app.debugDescription + "\n" + springboard.debugDescription)
        XCTAssertEqual(springboard.buttons["footer"].label, "Subscribe")
        XCTAssertTrue(springboard.staticTexts["For testing purposes only. You will not be charged for confirming this purchase."].exists)
        XCTAssertFalse(app.alerts["Subscription status"].exists)
        close.tap()
    }
}
