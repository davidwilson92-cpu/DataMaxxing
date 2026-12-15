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
        // Each test selects its account before launching. Avoid starting a second
        // StoreKit catalogue just to terminate the first one mid-load.
    }

    override func tearDownWithError() throws {
        app?.terminate()
        session?.clearTransactions()
    }

    func testBrandedButtonShowsAppleConfirmationBeforeCancellation() {
        app.launch()
        let monthly = app.buttons["Monthly"]
        XCTAssertTrue(monthly.waitForExistence(timeout: 15)); monthly.tap()
        let buy = app.buttons["Start 7-day free trial"].firstMatch
        XCTAssertTrue(buy.waitForExistence(timeout: 15)); buy.tap()
        cancelAppleConfirmation(name: "Branded button - Apple confirmation")
        XCTAssertTrue(app.alerts["Subscription status"].waitForExistence(timeout: 10))
        XCTAssertTrue(session.allTransactions().isEmpty)
    }

    func testLaunchPaywallExplainsPlansWithoutDiagnostics() {
        app.launch()
        XCTAssertTrue(app.staticTexts["Choose your plan"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["Manage subscription"].exists)
        XCTAssertTrue(app.buttons["Restore purchases"].exists)
        XCTAssertTrue(app.staticTexts["Single posts only. One brand. Up to 100 posts a month. Campaigns require Premium."].exists)
        XCTAssertTrue(app.staticTexts["Single posts and Campaigns. Two brands. Up to 250 posts a month."].exists)
        XCTAssertFalse(app.buttons["Purchase checks"].exists)
        XCTAssertFalse(app.buttons["Purchase support details"].exists)
        XCTAssertFalse(app.staticTexts["Apple-only purchase test"].exists)
        let capture = XCTAttachment(screenshot: app.screenshot())
        capture.name = "Clean launch paywall"; capture.lifetime = .keepAlways; add(capture)
    }

    func testBasicTrialExplainsUpgradeWithoutAnotherCheckout() {
        openAccountPlan("--fixture-basic-trial")
        let manage = app.buttons["Manage subscription"]
        XCTAssertTrue(manage.waitForExistence(timeout: 10))
        XCTAssertTrue(manage.isEnabled)
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label == %@", "Manage subscription")).count, 1)
        let upgrade = app.buttons["Upgrade to Premium"]
        XCTAssertTrue(upgrade.waitForExistence(timeout: 12))
        XCTAssertTrue(upgrade.isEnabled)
        XCTAssertFalse(app.buttons["Switch to Basic"].exists)
        XCTAssertTrue(app.staticTexts["Changing plans can end your free trial. Check Apple’s price and start date before confirming."].exists)
        XCTAssertTrue(app.staticTexts["Premium"].waitForExistence(timeout: 12))
        for _ in 0..<4 where !upgrade.isHittable { app.swipeUp() }
        XCTAssertTrue(upgrade.isHittable)
        let capture = XCTAttachment(screenshot: app.screenshot())
        capture.name = "Basic trial to Premium"; capture.lifetime = .keepAlways; add(capture)
        assertNoExtraBillingButtons()
    }

    func testActiveApplePlanHasOneManagementActionAndNoSecondCheckout() {
        openAccountPlan("--fixture-active-apple")
        XCTAssertTrue(app.buttons["Manage subscription"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["Monthly"].exists)
        XCTAssertTrue(app.staticTexts["Premium"].waitForExistence(timeout: 12))
        XCTAssertTrue(app.buttons["Switch to Basic"].waitForExistence(timeout: 12))
        XCTAssertFalse(app.buttons["Upgrade to Premium"].exists)
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label == %@", "Manage subscription")).count, 1)
        XCTAssertTrue(app.buttons["Restore purchases"].exists)
        assertNoExtraBillingButtons()
    }

    func testTemporaryPremiumShowsAccessWithoutAppleActions() {
        openAccountPlan("--fixture-temporary-premium")
        let note = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Temporary Premium access through")).firstMatch
        XCTAssertTrue(note.waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Manage subscription"].exists)
        XCTAssertFalse(app.buttons["Monthly"].exists)
        XCTAssertFalse(app.buttons["Upgrade to Premium"].exists)
        XCTAssertFalse(app.buttons["Switch to Basic"].exists)
        assertNoExtraBillingButtons()
    }

    private func assertNoExtraBillingButtons() {
        for name in ["Subscribe", "Start 7-day free trial", "Change plan with Apple", "Manage Apple subscription"] {
            XCTAssertFalse(app.buttons[name].exists, name)
        }
    }

    private func openAccountPlan(_ scenario: String) {
        app.launchArguments.append(scenario)
        app.launch()
        let tab = app.buttons["tab-Account"]
        XCTAssertTrue(tab.waitForExistence(timeout: 15))
        tab.tap()
        for target in [app.staticTexts["Plan & help"], app.buttons["Subscriptions"]] {
            XCTAssertTrue(target.waitForExistence(timeout: 8))
            for _ in 0..<5 where !target.isHittable { app.swipeUp() }
            target.tap()
        }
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
