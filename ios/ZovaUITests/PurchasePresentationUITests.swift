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
        app.launchArguments = ["--native-fixture", "--fixture-membership", "--fixture-storekit"]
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

    func testLaunchPaywallExplainsPlansWithoutDiagnostics() {
        XCTAssertTrue(app.staticTexts["Choose your plan"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.staticTexts["Single posts only. One brand. Up to 100 posts a month. Campaigns require Premium."].exists)
        XCTAssertTrue(app.staticTexts["Single posts and Campaigns. Two brands. Up to 250 posts a month."].exists)
        XCTAssertFalse(app.buttons["Purchase checks"].exists)
        XCTAssertFalse(app.buttons["Purchase support details"].exists)
        XCTAssertFalse(app.staticTexts["Apple-only purchase test"].exists)
        let capture = XCTAttachment(screenshot: app.screenshot())
        capture.name = "Clean launch paywall"; capture.lifetime = .keepAlways; add(capture)
    }

    private func cancelAppleConfirmation(name: String) {
        // Observed on iOS 26.2: the system sheet has a Close button (identifier
        // dismiss), a Subscribe footer and a notice that no charge is made.
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let close = springboard.buttons["dismiss"]
        let shown = close.waitForExistence(timeout: 15)
        let capture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        capture.name = name; capture.lifetime = .keepAlways; add(capture)
        XCTAssertTrue(shown, app.debugDescription + "\n" + springboard.debugDescription)
        XCTAssertEqual(springboard.buttons["footer"].label, "Subscribe")
        XCTAssertTrue(springboard.staticTexts["For testing purposes only. You will not be charged for confirming this purchase."].exists)
        XCTAssertFalse(app.alerts["Subscription status"].exists)
        close.tap()
    }
}
