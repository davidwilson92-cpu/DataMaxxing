import XCTest
import StoreKitTest

final class ZovaUITests: XCTestCase {
    func testSlowPerformanceReadDoesNotLockNavigation() {
        let app = XCUIApplication()
        app.launchArguments = ["--native-fixture", "--fixture-slow-performance"]
        app.launch()
        let performance = app.buttons["tab-Performance"]
        XCTAssertTrue(performance.waitForExistence(timeout: 12)); performance.tap()
        XCTAssertTrue(app.staticTexts["Reading your accounts…"].waitForExistence(timeout: 5))
        let account = app.buttons["tab-Account"]
        XCTAssertTrue(account.isEnabled); account.tap()
        XCTAssertTrue(app.staticTexts["Plan & help"].waitForExistence(timeout: 5))
        app.buttons["tab-Studio"].tap()
        XCTAssertTrue(app.buttons["tab-Performance"].isEnabled)
    }
    func testSupportAnswerThenConfirmedHandoff() {
        verifySupportHandoff(notified: true)
    }
    func testSavedSupportRequestSurvivesUncertainEmail() {
        verifySupportHandoff(notified: false)
    }
    private func verifySupportHandoff(notified: Bool) {
        let app = XCUIApplication()
        app.launchArguments = ["--native-fixture"]
        if !notified { app.launchArguments.append("--fixture-support-mail-uncertain") }
        app.launch()
        let tab = app.buttons["tab-Account"]
        XCTAssertTrue(tab.waitForExistence(timeout: 12))
        tab.tap()
        let help = app.staticTexts["Plan & help"]
        XCTAssertTrue(help.waitForExistence(timeout: 8))
        reveal(help, in: app)
        help.tap()
        for id in ["open-support", "support-example", "support-ask"] {
            let control = app.buttons[id]
            XCTAssertTrue(control.waitForExistence(timeout: 6))
            reveal(control, in: app)
            control.tap()
        }
        XCTAssertTrue(app.staticTexts["support-answer"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["support-send"].exists)
        let contact = app.buttons["support-review"]
        reveal(contact, in: app)
        contact.tap()
        let send = app.buttons["support-send"]
        XCTAssertTrue(send.waitForExistence(timeout: 5))
        reveal(send, in: app)
        send.tap()
        XCTAssertTrue(app.staticTexts["Reference ZV-TEST"].waitForExistence(timeout: 6))
        XCTAssertFalse(send.exists)
        if !notified {
            XCTAssertTrue(app.staticTexts["Email notification unconfirmed."].exists)
            XCTAssertFalse(app.staticTexts["Sent to Zova support"].exists)
            let history = app.buttons["support-history"]
            XCTAssertTrue(history.waitForExistence(timeout: 6))
            history.tap()
            XCTAssertTrue(app.buttons["Mark as resolved"].waitForExistence(timeout: 6))
        }
    }

    private func expandCampaignLibrary(_ app: XCUIApplication) {
        let toggle = app.buttons["campaign-library-toggle"]
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))
        reveal(toggle, in: app, down: true)
        if toggle.value as? String != "Expanded" { toggle.tap() }
    }

    func testCampaignRequiresAccountAndPreservesSavedLibrary() {
        let app = XCUIApplication()
        app.launchArguments = ["--native-fixture", "--fixture-disconnected"]
        app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout: 12))
        app.buttons["Campaign"].tap()
        let connect = app.buttons["campaign-connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 8))
        XCTAssertFalse(app.textFields["Campaign name"].exists)
        XCTAssertTrue(app.buttons["campaign-library-toggle"].exists)
        connect.tap()
        XCTAssertTrue(app.buttons["Social accounts"].waitForExistence(timeout: 8))
        XCTAssertTrue(app.buttons["Connect X"].exists)
    }

    func testCampaignLandingSeparatesBriefFromSavedWork() {
        let app = XCUIApplication()
        app.launchArguments = ["--native-fixture"]
        app.launch()
        let entry = app.buttons["Campaign"]
        XCTAssertTrue(entry.waitForExistence(timeout: 12)); entry.tap()
        let heading = app.staticTexts["Start a campaign"]
        XCTAssertTrue(heading.waitForExistence(timeout: 8))
        XCTAssertTrue(heading.isHittable)
        let toggle = app.buttons["campaign-library-toggle"]
        let files = app.buttons["campaign-library-files"]
        capture(app, "Campaign landing - start a campaign")
        XCTAssertEqual(toggle.value as? String, "Collapsed")
        XCTAssertFalse(app.buttons["saved-campaign-6"].exists)
        XCTAssertGreaterThanOrEqual(toggle.frame.height, 44)
        XCTAssertGreaterThanOrEqual(files.frame.height, 44)
        files.tap()
        XCTAssertTrue(app.navigationBars["Saved files"].waitForExistence(timeout: 8))
        XCTAssertTrue(app.textFields["Search saved media"].exists)
        XCTAssertFalse(app.buttons["Use selected (0)"].exists)
        app.buttons["Videos"].tap()
        XCTAssertTrue(app.staticTexts["Studio tour.mp4"].waitForExistence(timeout: 8))
        app.buttons["Preview Studio tour.mp4"].tap()
        let closePreview = app.buttons["Close Media preview"]
        XCTAssertTrue(closePreview.waitForExistence(timeout: 8)); closePreview.tap()
        app.buttons["Done"].tap()
        expandCampaignLibrary(app)
        XCTAssertTrue(app.buttons["saved-campaign-6"].waitForExistence(timeout: 8))
        capture(app, "Campaign landing - saved campaigns expanded")
        toggle.tap()
        XCTAssertFalse(app.buttons["saved-campaign-6"].exists)
        XCTAssertTrue(app.textFields["Campaign name"].exists)
    }
    func testRegistrationUsesNativeFieldsAndRequiresConsent() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-fresh-install", "--native-fixture", "--fixture-login"]
        app.launch()
        let register = app.buttons["Create an account"]
        XCTAssertTrue(register.waitForExistence(timeout: 12))
        capture(app, "Zova sign in")
        reveal(register, in: app)
        register.tap()
        XCTAssertTrue(app.textFields["Name"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.secureTextFields["Confirm password"].exists)
        XCTAssertFalse(app.buttons["account-form-submit"].isEnabled)
        let consent = app.switches["signup-consent"]
        reveal(consent, in: app)
        XCTAssertTrue(consent.isHittable)
        XCTAssertEqual(consent.value as? String, "0")
        XCTAssertGreaterThan(consent.frame.minY, app.secureTextFields["Confirm password"].frame.minY)
        capture(app, "Zova create account - explicit consent")
        let signIn = app.buttons["Already have an account? Sign in"]
        reveal(signIn, in: app, down: true)
        signIn.tap()
        XCTAssertTrue(app.buttons["continue-zova"].waitForExistence(timeout: 5))
    }
    func testRegistrationPasswordsRevealIndependentlyAndStartMasked() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-fresh-install", "--native-fixture", "--fixture-login"]
        app.launch()
        let register = app.buttons["Create an account"]
        XCTAssertTrue(register.waitForExistence(timeout: 12))
        reveal(register, in: app)
        register.tap()
        let masked = app.secureTextFields["New password"]
        XCTAssertTrue(masked.waitForExistence(timeout: 20))
        let show = app.buttons["Show new password"]
        reveal(show, in: app)
        assertTarget(show, app: app)
        XCTAssertEqual(show.frame.height, 44, accuracy: 0.001)
        // Use manual entry instead of typing through iOS's password generator.
        show.tap()
        let plain = app.textFields["New password"]
        XCTAssertTrue(plain.waitForExistence(timeout: 5))
        plain.tap()
        plain.typeText("Fixture12345\n")
        XCTAssertEqual(plain.value as? String, "Fixture12345")
        XCTAssertTrue(app.secureTextFields["Confirm password"].exists)
        XCTAssertTrue(app.buttons["Show confirm password"].exists)
        capture(app, "Registration visible synthetic password")
        let hide = app.buttons["Hide new password"]
        reveal(hide, in: app)
        hide.tap()
        XCTAssertTrue(masked.waitForExistence(timeout: 5))
        XCTAssertFalse(plain.exists)
        XCTAssertNotEqual(masked.value as? String, "Fixture12345")
        capture(app, "Registration masked password")
        reveal(show, in: app)
        show.tap()
        XCTAssertTrue(plain.waitForExistence(timeout: 5))
        XCTAssertEqual(plain.value as? String, "Fixture12345")
        XCTAssertFalse(app.buttons["account-form-submit"].isEnabled)
    }
    func testMembershipAccountActionsScrollWithoutOverlapping() {
        let app = XCUIApplication()
        app.launchArguments = ["--native-fixture", "--fixture-membership",
            "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Choose your plan"].waitForExistence(timeout: 12))
        let deletion = app.buttons["membership-delete-account"]
        XCTAssertFalse(deletion.isHittable, "Account deletion must not float over the plans")
        reveal(deletion, in: app)
        XCTAssertTrue(deletion.isHittable)
        let signOut = app.buttons["Sign out"]
        XCTAssertTrue(signOut.isHittable)
        XCTAssertGreaterThanOrEqual(deletion.frame.minY, signOut.frame.maxY)
        XCTAssertGreaterThanOrEqual(deletion.frame.height, 44)
        capture(app, "Subscription account controls - largest text")
        app.swipeDown(); app.swipeDown(); app.swipeDown()
        XCTAssertFalse(deletion.isHittable)
    }

    override func setUp() {
        super.setUp()
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .portrait
    }
    override func tearDown() {
        // XCTest can abort a failing method before its Swift defer executes.
        // A landscape failure must not change the orientation of later tests.
        XCUIDevice.shared.orientation = .portrait
        super.tearDown()
    }
    func testPasswordRecoveryReturnsToNativeSignIn() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-fresh-install"]
        app.launch()
        let recovery = app.buttons["Forgot password?"]
        XCTAssertTrue(recovery.waitForExistence(timeout: 12))
        recovery.tap()
        XCTAssertTrue(app.navigationBars["Reset password"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Send reset link"].isEnabled)
        app.buttons["Done"].tap()
        XCTAssertTrue(app.secureTextFields["Password"].waitForExistence(timeout: 5))
    }
    func testWelcomeAcceptsCredentialsInsideZova() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-fresh-install", "--native-fixture", "--fixture-login"]
        app.launch()
        let email = app.textFields["Email address"]
        let password = app.secureTextFields["Password"]
        let submit = app.buttons["continue-zova"]
        XCTAssertTrue(email.waitForExistence(timeout: 12))
        XCTAssertFalse(submit.isEnabled)
        email.tap()
        email.typeText("creator@example.test")
        password.tap()
        password.typeText("wrong-password\n")
        XCTAssertTrue(app.staticTexts["Incorrect email or password."].waitForExistence(timeout: 8))
        password.tap()
        password.typeText("example-password\n")
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout: 12))
        app.terminate()
        app.launchArguments = ["--native-fixture", "--fixture-login"]
        app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout: 12))
        XCTAssertFalse(app.secureTextFields["Password"].exists)
    }
    func testSavedMediaAtLargestTextKeepsSelectionAndDismissalReachable() {
        let app=XCUIApplication();app.launchArguments=["--native-fixture","-UIPreferredContentSizeCategoryName","UICTContentSizeCategoryAccessibilityXXXL"];app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout:12));app.buttons["Campaign"].tap()
        let library=app.buttons["Saved media"]
        for _ in 0..<8 where !library.isHittable {app.swipeUp()}
        XCTAssertTrue(library.isHittable);library.tap()
        let photo=app.buttons["library-asset-51"]
        XCTAssertTrue(photo.waitForExistence(timeout:8));photo.tap()
        XCTAssertTrue(app.buttons["Use selected (1)"].isHittable)
        XCTAssertTrue(app.buttons["Cancel"].isHittable)
        capture(app,"Saved media — largest accessibility text")
        app.buttons["Cancel"].tap()
        XCTAssertFalse(app.buttons["Remove Pottery wheel.jpg"].exists)
    }
    func testSavedMediaCanBeReusedAndCancelledWithoutChangingBrief() {
        let app=XCUIApplication();app.launchArguments=["--native-fixture"];app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout:12));app.buttons["Campaign"].tap()
        let library=app.buttons["Saved media"]
        for _ in 0..<5 where !library.isHittable {app.swipeUp()}
        XCTAssertTrue(library.isHittable);library.tap()
        let photo=app.buttons["library-asset-51"]
        XCTAssertTrue(photo.waitForExistence(timeout:8));photo.tap()
        app.buttons["Videos"].tap()
        let video=app.buttons["library-asset-52"]
        XCTAssertTrue(video.waitForExistence(timeout:8));video.tap()
        XCTAssertTrue(app.buttons["Use selected (2)"].exists)
        video.tap();app.buttons["All"].tap()
        XCTAssertTrue(app.buttons["library-asset-51"].waitForExistence(timeout:8))
        XCTAssertTrue(app.buttons["Use selected (1)"].exists)
        XCTAssertEqual(photo.value as? String,"Selected")
        capture(app,"Saved media — selectable owned assets")
        app.buttons["Use selected (1)"].tap()
        XCTAssertTrue(app.buttons["Remove Pottery wheel.jpg"].waitForExistence(timeout:8))
        library.tap();XCTAssertTrue(photo.waitForExistence(timeout:8));XCTAssertFalse(photo.isEnabled)
        app.buttons["library-asset-52"].tap();app.buttons["Cancel"].tap()
        XCTAssertFalse(app.buttons["Remove Studio tour.mp4"].exists)
        app.buttons["close-campaign"].tap();app.buttons["Campaign"].tap()
        for _ in 0..<5 where !app.buttons["Remove Pottery wheel.jpg"].isHittable {app.swipeUp()}
        XCTAssertTrue(app.buttons["Remove Pottery wheel.jpg"].exists)
        app.buttons["Remove Pottery wheel.jpg"].tap();library.tap()
        XCTAssertTrue(photo.waitForExistence(timeout:8));XCTAssertTrue(photo.isEnabled)
        XCTAssertEqual(photo.value as? String,"Not selected")
        app.buttons["Cancel"].tap()
    }
    func testCampaignCompactToolbarKeepsPostVisibleAndNavigationAvailable() {
        let app=XCUIApplication();app.launchArguments=["--native-fixture"];app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout:12));app.buttons["Campaign"].tap()
        expandCampaignLibrary(app)
        let saved=app.buttons["saved-campaign-6"]
        XCTAssertTrue(saved.waitForExistence(timeout:8));saved.tap()
        let all=app.buttons["campaign-all"], calendar=app.buttons["Calendar"]
        XCTAssertTrue(all.waitForExistence(timeout:8))
        XCTAssertTrue(app.staticTexts["Try the wheel."].isHittable,"First caption should be visible without scrolling")
        XCTAssertEqual(app.staticTexts["campaign-publication-summary"].label,"1 draft")
        XCTAssertLessThan(calendar.frame.maxY-all.frame.minY,150,"Controls should occupy two compact rows")
        XCTAssertGreaterThanOrEqual(app.buttons["campaign-actions"].frame.height,44)
        XCTAssertGreaterThanOrEqual(all.frame.height,44)
        XCTAssertGreaterThanOrEqual(app.buttons["Edit post"].frame.height,44)
        capture(app,"Campaign — white backdrop with compact black toolbar")
        calendar.tap()
        XCTAssertTrue(app.buttons["Next month"].waitForExistence(timeout:5))
        app.buttons["Previews"].tap()
        app.buttons["Sort by"].tap();app.buttons["Platform"].tap()
        XCTAssertTrue(app.staticTexts["Try the wheel."].exists)
        let back = app.buttons["campaign-back"]
        XCTAssertTrue(back.waitForExistence(timeout: 5)); back.tap()
        let forward = app.buttons["campaign-forward"]
        XCTAssertTrue(forward.waitForExistence(timeout: 5)); forward.tap()
        XCTAssertTrue(all.waitForExistence(timeout: 5))
        all.tap();XCTAssertTrue(saved.waitForExistence(timeout:5))
    }
    func testCampaignToolbarSupportsAccessibilityText() {
        let app=XCUIApplication()
        app.launchArguments=["--native-fixture","-UIPreferredContentSizeCategoryName","UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout:12));app.buttons["Campaign"].tap()
        expandCampaignLibrary(app)
        let saved=app.buttons["saved-campaign-6"]
        XCTAssertTrue(saved.waitForExistence(timeout:8));reveal(saved,in:app);saved.tap()
        let menu=app.buttons["campaign-actions"]
        XCTAssertTrue(menu.waitForExistence(timeout:8));reveal(menu,in:app)
        XCTAssertTrue(menu.isHittable)
        XCTAssertLessThanOrEqual(menu.frame.maxX,app.frame.maxX)
        capture(app,"Campaign — compact toolbar at accessibility text size")
        menu.tap();app.buttons["Reuse campaign"].tap()
        let cancel=app.buttons["Cancel"];XCTAssertTrue(cancel.waitForExistence(timeout:8));reveal(cancel,in:app);cancel.tap()
        // Cancelling the expanded form preserves its scroll offset; return to the toolbar above.
        let all=app.buttons["campaign-all"];reveal(all,in:app,down:true);all.tap()
        XCTAssertTrue(saved.waitForExistence(timeout:8))
    }
    func testCampaignToolsCancelWithoutChangingSavedPlan() {
        let app=XCUIApplication();app.launchArguments=["--native-fixture"];app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout:12));app.buttons["Campaign"].tap()
        expandCampaignLibrary(app)
        let saved=app.buttons["saved-campaign-6"]
        XCTAssertTrue(saved.waitForExistence(timeout:8));saved.tap()
        for title in ["Move remaining dates","Reuse campaign","Add posts"] {
            let menu=app.buttons["campaign-actions"];reveal(menu,in:app);menu.tap()
            app.buttons[title].tap()
            let cancel=app.buttons["Cancel"];XCTAssertTrue(cancel.waitForExistence(timeout:8));reveal(cancel,in:app);cancel.tap()
            XCTAssertFalse(app.buttons["Cancel"].exists)
            XCTAssertTrue(app.staticTexts["Try the wheel."].exists)
        }
    }
    func testCampaignPauseAndImprovementPreviewKeepOriginalUntilApply() {
        let app=XCUIApplication();app.launchArguments=["--native-fixture"];app.launch()
        XCTAssertTrue(app.buttons["Campaign"].waitForExistence(timeout:12));app.buttons["Campaign"].tap()
        expandCampaignLibrary(app)
        let saved=app.buttons["saved-campaign-6"]
        XCTAssertTrue(saved.waitForExistence(timeout:8));saved.tap()
        let menu=app.buttons["campaign-actions"]
        XCTAssertTrue(menu.waitForExistence(timeout:8));menu.tap()
        app.buttons["Pause campaign"].tap()
        let pause=app.buttons["Pause campaign"];XCTAssertTrue(pause.waitForExistence(timeout:8));reveal(pause,in:app);pause.tap()
        XCTAssertTrue(app.staticTexts["Paused · drafts kept"].waitForExistence(timeout:8))
        app.buttons["campaign-improve"].tap()
        let preview=app.buttons["Preview changes"];XCTAssertTrue(preview.waitForExistence(timeout:8));reveal(preview,in:app);preview.tap()
        let evidence=app.buttons["An idea to test"];XCTAssertTrue(evidence.waitForExistence(timeout:8));reveal(evidence,in:app);evidence.tap()
        XCTAssertTrue(app.staticTexts["Not enough fresh performance evidence for this recommendation. Results are not predicted."].exists)
        capture(app,"Campaign — evidence distinguishes a test from measured results")
        evidence.tap()
        let original=app.buttons["Original caption"];XCTAssertTrue(original.waitForExistence(timeout:8));reveal(original,in:app);original.tap()
        XCTAssertTrue(app.staticTexts["Try the wheel."].firstMatch.exists)
        capture(app,"Campaign — improvement preview retains original")
        let apply=app.buttons["campaign-apply-improvements"];reveal(apply,in:app);apply.tap()
        XCTAssertTrue(app.staticTexts["Your first pot starts with one small ball of clay."].waitForExistence(timeout:8))
        XCTAssertFalse(app.buttons["Original caption"].exists)
    }
    func testUnfinishedCampaignRestoresAfterReturningToStudio() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        let entry = app.buttons["Campaign"]
        XCTAssertTrue(entry.waitForExistence(timeout: 12)); entry.tap()
        let brief = app.textViews["Campaign brief"]
        XCTAssertTrue(brief.waitForExistence(timeout: 8)); brief.tap(); brief.typeText("Saturday alterations")
        app.buttons["close-campaign"].tap(); entry.tap()
        XCTAssertTrue(brief.waitForExistence(timeout: 8))
        XCTAssertEqual(brief.value as? String, "Saturday alterations")
    }

    func testEditCampaignAndReadItsPerformance() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        let entry = app.buttons["Campaign"]
        XCTAssertTrue(entry.waitForExistence(timeout: 12)); entry.tap()
        expandCampaignLibrary(app)
        let campaign = app.buttons["saved-campaign-6"]
        XCTAssertTrue(campaign.waitForExistence(timeout: 8)); campaign.tap()
        let edit = app.buttons["Edit post"]
        XCTAssertTrue(edit.waitForExistence(timeout: 8)); edit.tap()
        let caption = app.textFields["Caption"].exists ? app.textFields["Caption"] : app.textViews["Caption"]
        XCTAssertTrue(caption.waitForExistence(timeout: 5)); caption.tap(); caption.typeText(" Friday.")
        let save = app.buttons["Save changes"]; reveal(save, in: app); save.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Friday.")).firstMatch.waitForExistence(timeout: 8))
        app.buttons["close-campaign"].tap(); app.buttons["tab-Performance"].tap()
        let campaigns = app.buttons["Campaigns"]; XCTAssertTrue(campaigns.waitForExistence(timeout: 8)); campaigns.tap()
        XCTAssertTrue(app.staticTexts["1 of 2 published posts measured"].waitForExistence(timeout: 8))
    }

    func testUnapprovedFacebookConnectionIsExplainedWithoutOpeningLogin() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["tab-Account"].waitForExistence(timeout: 12)); app.buttons["tab-Account"].tap()
        let socials = app.buttons["Social accounts"]
        XCTAssertTrue(socials.waitForExistence(timeout: 8)); socials.tap()
        let notice = app.staticTexts["facebook-coming-soon"]
        reveal(notice, in: app)
        XCTAssertTrue(notice.exists)
        XCTAssertTrue(app.buttons["Refresh Facebook availability"].exists)
        XCTAssertFalse(notice.label.contains("coming soon"))
        XCTAssertFalse(app.buttons["Connect Facebook"].exists)
        XCTAssertTrue(app.buttons["Connection options"].exists, "Existing Instagram connection remains available")
        capture(app, "Native Facebook availability before Meta customer approval")
    }
    func testReviewRetainsAllThreadPostsAndDisconnectedDestination() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture", "--fixture-thread", "--fixture-unconnected"]; app.launch()
        XCTAssertTrue(app.buttons["next-move"].waitForExistence(timeout: 12)); app.buttons["next-move"].tap()
        XCTAssertTrue(app.buttons["Draft post"].waitForExistence(timeout: 8)); app.buttons["Draft post"].tap()
        let review = app.buttons["review-draft"]; XCTAssertTrue(review.waitForExistence(timeout: 8)); reveal(review, in: app); review.tap()
        XCTAssertTrue(app.staticTexts["Synthetic thread part 1"].waitForExistence(timeout: 8))
        reveal(app.staticTexts["Synthetic thread part 5"], in: app)
        XCTAssertTrue(app.buttons["Connect X"].exists)
        XCTAssertFalse(app.buttons["Review final post"].isEnabled)
        capture(app, "Review — five posts retained with connection recovery")
        app.buttons["Remove from this review"].tap()
        XCTAssertTrue(app.staticTexts["Select a platform above. Your captions stay saved."].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Close Review post"].exists)
        XCTAssertFalse(app.alerts.firstMatch.exists)
    }

    func testPostOptionsBuffersIncompleteLinkAndKeyboardDismissesOnBackground() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["Post options"].waitForExistence(timeout: 12)); app.buttons["Post options"].tap()
        let link = app.textFields["Source link"]
        XCTAssertTrue(link.waitForExistence(timeout: 5)); link.tap(); link.typeText("htt")
        XCTAssertTrue(app.keyboards.firstMatch.exists)
        app.staticTexts["Post options"].firstMatch.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForNonExistence(timeout: 5))
        XCTAssertFalse(app.alerts.firstMatch.exists)
        app.buttons["Done"].tap()
        XCTAssertTrue(app.buttons["Close Post options"].exists, "Invalid partial URL must keep the sheet open")
        XCTAssertFalse(app.alerts.firstMatch.exists)
        capture(app, "Post options — incomplete link retained inline")
    }
    func testNativeProductTabsAndNextMoveContainNoEmbeddedWebScreens() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["next-move"].waitForExistence(timeout: 12))
        capture(app, "Native Studio — empty")
        XCTAssertEqual(app.webViews.count, 0)
        app.buttons["next-move"].tap()
        XCTAssertTrue(app.staticTexts["AI recommendation"].waitForExistence(timeout: 8))
        XCTAssertTrue(app.buttons["An idea to test"].exists)
        app.buttons["An idea to test"].tap()
        XCTAssertTrue(app.staticTexts["Not enough fresh performance evidence for this recommendation. Results are not predicted."].exists)
        app.buttons["An idea to test"].tap()
        capture(app, "Native Next Move — mobile parity")
        app.buttons["Next idea"].tap(); app.buttons["Next idea"].tap(); app.buttons["Next idea"].tap()
        XCTAssertTrue(app.staticTexts["Idea 4"].waitForExistence(timeout: 8))
        app.buttons["your-strategy"].tap()
        XCTAssertTrue(app.textFields["You and your audience"].exists || app.textViews["You and your audience"].exists)
        capture(app, "Native Strategy — two inputs")
        app.buttons["Close Your strategy"].tap()
        for tab in ["Schedule", "Performance", "Account"] {
            app.buttons["tab-" + tab].tap()
            XCTAssertTrue(app.staticTexts[tab].firstMatch.waitForExistence(timeout: 8))
            capture(app, "Native " + tab + " — mobile parity")
            XCTAssertEqual(app.webViews.count, 0)
        }
    }

    func testNativeComposerMovesSentIdeaIntoTranscriptAndKeepsEditableCaption() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        let composer = app.textFields["post-composer"]
        XCTAssertTrue(composer.waitForExistence(timeout: 12))
        composer.tap(); composer.typeText("A simple pottery tip")
        capture(app, "Native Studio — keyboard")
        XCTAssertTrue(app.keyboards.firstMatch.exists, "Background saving must keep the keyboard open")
        XCTAssertFalse(app.alerts.firstMatch.exists, "Typing must autosave without an alert: " + app.debugDescription)
        XCTAssertFalse(app.staticTexts["How can we grow your\nengagement today?"].exists)
        let send = app.buttons["Send idea"]
        let ready = expectation(for: NSPredicate(format: "enabled == true AND hittable == true"), evaluatedWith: send)
        wait(for: [ready], timeout: 10); send.tap()
        XCTAssertTrue(app.textFields["caption-0"].waitForExistence(timeout: 10), app.debugDescription)
        XCTAssertTrue(app.staticTexts["A simple pottery tip"].exists)
        XCTAssertFalse((composer.value as? String ?? "").contains("A simple pottery tip"))
        capture(app, "Native Studio — proposed caption")
        app.buttons["tab-Schedule"].tap(); app.buttons["tab-Studio"].tap()
        XCTAssertTrue(app.textFields["caption-0"].exists)
        XCTAssertEqual(app.webViews.count, 0)
    }
    func testStrategyEditsPersistAndIdeaOpensInNativeStudio() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["next-move"].waitForExistence(timeout: 12)); app.buttons["next-move"].tap()
        XCTAssertTrue(app.buttons["your-strategy"].waitForExistence(timeout: 8)); app.buttons["your-strategy"].tap()
        let direction = app.textFields["What would you like to post?"]
        XCTAssertTrue(direction.waitForExistence(timeout: 5)); direction.tap(); direction.typeText(" Include studio tours.")
        app.swipeUp()
        let update = app.buttons["Update my strategy ✦"]
        XCTAssertTrue(update.waitForExistence(timeout: 5)); update.tap()
        let save = app.buttons["Save strategy"]
        for _ in 0..<3 { if save.isHittable { break }; app.swipeUp() }
        XCTAssertTrue(save.waitForExistence(timeout: 8)); save.tap()
        XCTAssertTrue(app.staticTexts["Saved to your brand"].waitForExistence(timeout: 8))
        let close = app.buttons["Close Your strategy"]
        let nextMove = app.buttons["next-move"]
        for _ in 0..<4 where !close.isHittable && !nextMove.isHittable {
            app.swipeDown()
        }
        if close.isHittable { close.tap() }
        XCTAssertTrue(nextMove.waitForExistence(timeout: 8))
        nextMove.tap()
        XCTAssertTrue(app.buttons["your-strategy"].waitForExistence(timeout: 8)); app.buttons["your-strategy"].tap()
        XCTAssertTrue((direction.value as? String ?? "").contains("Include studio tours."))
        app.buttons["Close Your strategy"].tap()
        XCTAssertTrue(nextMove.waitForExistence(timeout: 8))
        nextMove.tap()
        XCTAssertTrue(app.buttons["Draft post"].waitForExistence(timeout: 8)); app.buttons["Draft post"].tap()
        XCTAssertTrue(app.textFields["caption-0"].waitForExistence(timeout: 8))
        XCTAssertEqual(app.webViews.count, 0)
    }
    func testCaptionEditIsRetainedAndFinalReviewCanBeCancelledWithoutSending() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["next-move"].waitForExistence(timeout: 12)); app.buttons["next-move"].tap()
        XCTAssertTrue(app.buttons["Draft post"].waitForExistence(timeout: 8)); app.buttons["Draft post"].tap()
        let caption = app.textFields["caption-0"]
        XCTAssertTrue(caption.waitForExistence(timeout: 8)); caption.tap(); caption.typeText(" Come join us.")
        XCTAssertTrue(app.buttons["finish-editing"].waitForExistence(timeout: 5)); app.buttons["finish-editing"].tap()
        app.buttons["More caption options"].tap(); app.buttons["Preview"].tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Come join us.")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(app.webViews.count, 0); app.buttons["Close Preview"].tap()
        let review = app.buttons["review-draft"]
        for _ in 0..<3 { if review.isHittable { break }; app.swipeUp() }
        XCTAssertTrue(review.isHittable, app.debugDescription); review.tap()
        let finalReview = app.buttons["Review final post"]
        XCTAssertTrue(finalReview.waitForExistence(timeout: 8)); finalReview.tap()
        XCTAssertTrue(app.buttons["confirm-publication"].waitForExistence(timeout: 8))
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Come join us.")).firstMatch.exists)
        capture(app, "Native immutable final review — no publication")
        app.buttons["Close Confirm publish"].tap()
        app.buttons["tab-Schedule"].tap()
        XCTAssertTrue(app.buttons["Saved posts"].waitForExistence(timeout: 8)); app.buttons["Saved posts"].tap()
        XCTAssertTrue(app.buttons.containing(NSPredicate(format: "label CONTAINS %@", "pottery studio")).firstMatch.waitForExistence(timeout: 8))
        app.buttons["tab-Studio"].tap()
        XCTAssertTrue((caption.value as? String ?? "").contains("Come join us."))
        XCTAssertEqual(app.webViews.count, 0)
    }
    func testTikTokRequiresChosenPrivacyAndFreshCommercialConsent() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture", "--fixture-tiktok"]; app.launch()
        XCTAssertTrue(app.buttons["next-move"].waitForExistence(timeout: 12)); app.buttons["next-move"].tap()
        XCTAssertTrue(app.buttons["Draft post"].waitForExistence(timeout: 8)); app.buttons["Draft post"].tap()
        let review = app.buttons["review-draft"]
        XCTAssertTrue(review.waitForExistence(timeout: 8))
        for _ in 0..<3 { if review.isHittable { break }; app.swipeUp() }
        review.tap()
        let privacy = app.buttons["tiktok-privacy"], consent = app.switches["tiktok-consent"], finalReview = app.buttons["Review final post"]
        XCTAssertTrue(privacy.waitForExistence(timeout: 8))
        XCTAssertEqual(consent.value as? String, "0"); XCTAssertFalse(finalReview.isEnabled)
        privacy.tap(); app.buttons["Everyone"].tap()
        consent.tap(); XCTAssertTrue(finalReview.isEnabled)
        app.switches["Promotes a brand, product or service"].tap()
        XCTAssertEqual(consent.value as? String, "0"); XCTAssertFalse(finalReview.isEnabled)
        app.switches["Your brand"].tap()
        for _ in 0..<3 { if consent.isHittable { break }; app.swipeUp() }
        consent.tap(); XCTAssertTrue(finalReview.isEnabled)
        capture(app, "Native TikTok — explicit privacy and commercial consent")
        app.swipeDown(); privacy.tap(); app.buttons["Only me"].tap()
        XCTAssertEqual(consent.value as? String, "0"); XCTAssertFalse(finalReview.isEnabled)
        XCTAssertEqual(app.webViews.count, 0)
    }
    private func capture(_ app: XCUIApplication, _ name: String) {
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot()); attachment.name = name; attachment.lifetime = .keepAlways; add(attachment)
    }
    private func reveal(_ element: XCUIElement, in app: XCUIApplication, down: Bool = false) {
        for _ in 0..<12 {
            if element.isHittable { return }
            let frame = element.frame
            let above = !frame.isEmpty && frame.midY < app.frame.midY
            if down || above { app.swipeDown() } else { app.swipeUp() }
        }
        XCTAssertTrue(element.isHittable, app.debugDescription)
    }
    private func assertTarget(_ element: XCUIElement, app: XCUIApplication) {
        XCTAssertTrue(element.isHittable, app.debugDescription)
        XCTAssertGreaterThanOrEqual(element.frame.width, 43.5, element.identifier)
        XCTAssertGreaterThanOrEqual(element.frame.height, 43.5, element.identifier)
        XCTAssertGreaterThanOrEqual(element.frame.minX, app.frame.minX - 1)
        XCTAssertLessThanOrEqual(element.frame.maxX, app.frame.maxX + 1)
    }
    private func revealCalendarDay(_ day: XCUIElement, in app: XCUIApplication) {
        // Keep the row in view, then pan only far enough to expose the day.
        // Full-width flicks can overshoot a scaled cell and oscillate forever.
        for _ in 0..<12 {
            let frame = day.frame
            if day.isHittable && frame.minX >= 0 && frame.maxX <= app.frame.maxX { return }
            if frame.minY < app.frame.minY + 85 { app.swipeDown(); continue }
            if frame.maxY > app.frame.maxY - 100 { app.swipeUp(); continue }
            let y = (frame.midY - app.frame.minY) / app.frame.height
            let moveLeft = frame.maxX > app.frame.maxX - 24
            let overflow = moveLeft ? frame.maxX - (app.frame.maxX - 24) : app.frame.minX + 24 - frame.minX
            let distance = min(120, max(30, overflow)) / app.frame.width
            let startX: CGFloat = moveLeft ? 0.80 : 0.20
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: startX, dy: y))
            let end = app.coordinate(withNormalizedOffset: CGVector(dx: startX + (moveLeft ? -distance : distance), dy: y))
            start.press(forDuration: 0.15, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.3)
        }
        assertTarget(day, app: app)
    }
    func testInboxExampleCanBeOpenedWithoutSending() {
        let app = XCUIApplication()
        app.launchArguments = ["--native-fixture"]
        app.launch()
        let inbox = app.buttons["studio-inbox"]
        XCTAssertTrue(inbox.waitForExistence(timeout: 12))
        inbox.tap()
        let samples = app.buttons["inbox-samples"]
        XCTAssertTrue(samples.waitForExistence(timeout: 8))
        samples.tap()
        let comment = app.buttons["inbox-comment"].firstMatch
        XCTAssertTrue(comment.waitForExistence(timeout: 8))
        if !comment.isHittable { app.swipeUp() }
        comment.tap()
        XCTAssertTrue(app.navigationBars["Sample reply"].waitForExistence(timeout: 6))
        XCTAssertTrue(app.staticTexts["Fits your booking goal."].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Post reply"].exists)
    }
    func testThreadExplanationAndSecondaryTargets() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["brand-selector"].waitForExistence(timeout: 12))
        assertTarget(app.buttons["brand-selector"], app: app)
        assertTarget(app.buttons["Your posts"], app: app)
        let x = app.buttons["X"]
        if x.value as? String != "Selected" { x.tap() }
        XCTAssertTrue(app.staticTexts["One update, up to 280 characters."].waitForExistence(timeout: 5))
        app.buttons["x-format"].tap(); app.buttons["Thread · 3 posts"].tap()
        XCTAssertTrue(app.staticTexts["3 connected posts, read in order."].waitForExistence(timeout: 5))
        capture(app, "Native Studio — clear X formats and larger targets")
        app.buttons["tab-Schedule"].tap()
        XCTAssertTrue(app.buttons["Next month"].waitForExistence(timeout: 8))
        for name in ["Previous month", "Next month", "Refresh schedule", "Today"] { assertTarget(app.buttons[name], app: app) }
        assertTarget(app.buttons["calendar-day-1"], app: app)
    }
    func testAccessibilityLargestTextKeepsProductActionsReachable() {
        let app = XCUIApplication()
        // Exercise UIKit's size preference too, including newly presented sheets.
        app.launchArguments = ["--native-fixture", "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        XCTAssertTrue(app.buttons["next-move"].waitForExistence(timeout: 12))
        assertTarget(app.buttons["Your posts"], app: app)
        for tab in ["Studio", "Schedule", "Performance", "Account"] {
            assertTarget(app.buttons["tab-" + tab], app: app)
            XCTAssertLessThanOrEqual(app.buttons["tab-" + tab].frame.height, 80, "Navigation must leave room for content")
        }
        capture(app, "Native Studio — largest accessibility text")
        let composer = app.textFields["post-composer"]
        XCTAssertTrue(composer.isHittable, "An empty Studio must show where to type, without scrolling past its input: " + app.debugDescription)
        composer.tap(); composer.typeText("A large-text pottery idea")
        XCTAssertFalse(app.buttons["next-move"].exists, "Typing should make room above the keyboard")
        let send = app.buttons["Send idea"]; reveal(send, in: app); assertTarget(send, app: app)
        let ready = expectation(for: NSPredicate(format: "enabled == true"), evaluatedWith: send)
        wait(for: [ready], timeout: 10)
        capture(app, "Native Studio — largest text with keyboard and Send")
        send.tap(); XCTAssertTrue(app.textFields["caption-0"].waitForExistence(timeout: 10))
        app.buttons["next-move"].tap()
        XCTAssertTrue(app.staticTexts["next-move-title"].waitForExistence(timeout: 8))
        XCTAssertGreaterThan(app.staticTexts["next-move-title"].frame.height, 60, "The presented sheet must inherit the large text preference")
        capture(app, "Native Next Move — largest accessibility text")
        reveal(app.buttons["Draft post"], in: app)
        assertTarget(app.buttons["Draft post"], app: app)
        app.swipeDown(); app.swipeDown()
        // A downward gesture may already dismiss the sheet at its scroll boundary.
        // Verify the destination instead of tapping a button on a closed sheet.
        let closeMove = app.buttons["Close ✦ Next move"]
        if closeMove.exists { closeMove.tap() }
        XCTAssertTrue(app.buttons["tab-Schedule"].isHittable, "Next Move must return to the native navigation")
        app.buttons["tab-Schedule"].tap()
        XCTAssertTrue(app.buttons["Next month"].waitForExistence(timeout: 8))
        reveal(app.buttons["Next month"], in: app); assertTarget(app.buttons["Next month"], app: app)
        let day = app.buttons["calendar-day-1"]
        revealCalendarDay(day, in: app); assertTarget(day, app: app); day.tap()
        XCTAssertTrue(app.buttons["Show month"].waitForExistence(timeout: 5))
        capture(app, "Native Schedule — scaled calendar")
        app.buttons["tab-Performance"].tap()
        XCTAssertTrue(app.staticTexts["Performance"].waitForExistence(timeout: 8))
        capture(app, "Native Performance — largest accessibility text")
        app.buttons["tab-Account"].tap()
        XCTAssertTrue(app.buttons["Your details"].waitForExistence(timeout: 8))
        capture(app, "Native Account — largest accessibility text")
        XCTAssertFalse(app.alerts.firstMatch.exists, app.debugDescription)
    }
    func testLandscapeComposerAndAllTabsRemainUsable() {
        let app = XCUIApplication()
        XCUIDevice.shared.orientation = .landscapeLeft
        defer { app.terminate(); XCUIDevice.shared.orientation = .portrait }
        app.launchArguments = ["--native-fixture"]; app.launch()
        let composer = app.textFields["post-composer"]
        XCTAssertTrue(composer.waitForExistence(timeout: 12))
        XCTAssertTrue(composer.isHittable, "Studio must show the empty input without a swipe")
        XCTAssertGreaterThanOrEqual(composer.frame.minY, app.buttons["Your posts"].frame.maxY - 1,
                                    "The initial composer must clear the fixed header")
        capture(app, "Native landscape — initial composer")
        composer.tap(); composer.typeText("A landscape pottery idea")
        let send = app.buttons["Send idea"]; reveal(send, in: app)
        assertTarget(send, app: app); capture(app, "Native landscape — keyboard and Send")
        send.tap()
        XCTAssertTrue(app.textFields["caption-0"].waitForExistence(timeout: 10))
        for tab in ["Schedule", "Performance", "Account", "Studio"] {
            app.buttons["tab-" + tab].tap()
            switch tab {
            case "Schedule": XCTAssertTrue(app.buttons["calendar-day-1"].waitForExistence(timeout: 8))
            case "Performance": XCTAssertTrue(app.staticTexts["1,240"].waitForExistence(timeout: 8))
            case "Account": XCTAssertTrue(app.buttons["Your details"].waitForExistence(timeout: 8))
            default: XCTAssertTrue(app.textFields["caption-0"].waitForExistence(timeout: 8)); app.swipeDown()
            }
            capture(app, "Native landscape — " + tab)
        }
        XCTAssertTrue(app.textFields["caption-0"].exists)
        XCTAssertFalse(app.alerts.firstMatch.exists, app.debugDescription)
    }
    func testVoiceScanPopulatesFieldsAndSurvivesAccountNavigation() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["tab-Account"].waitForExistence(timeout: 12)); app.buttons["tab-Account"].tap()
        XCTAssertTrue(app.buttons["Your voice"].waitForExistence(timeout: 8)); app.buttons["Your voice"].tap()
        let scan = app.buttons["Scan recent posts"]; reveal(scan, in: app); scan.tap()
        XCTAssertTrue(app.staticTexts["Voice updated from recent captions."].waitForExistence(timeout: 8))
        XCTAssertEqual(app.textFields["Writing tone"].value as? String, "Warm, curious and conversational")
        app.buttons["tab-Studio"].tap(); app.buttons["tab-Account"].tap()
        XCTAssertEqual(app.textFields["Writing tone"].value as? String, "Warm, curious and conversational")
        reveal(app.textFields["Writing tone"], in: app, down: true)
        capture(app, "Native voice — saved scan fields")
        XCTAssertFalse(app.alerts.firstMatch.exists, app.debugDescription)
    }
    func testScheduledEditStopsDeliveryAndReturnsToSavedListWithoutRestart() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["tab-Schedule"].waitForExistence(timeout: 12)); app.buttons["tab-Schedule"].tap()
        let manage = app.buttons["Manage schedule →"]
        XCTAssertTrue(manage.waitForExistence(timeout: 8)); reveal(manage, in: app); manage.tap()
        app.buttons["Edit caption / media"].tap()
        app.buttons["Stop deliveries and edit"].tap()
        XCTAssertTrue(app.textFields["caption-0"].waitForExistence(timeout: 8))
        let schedule = app.buttons["tab-Schedule"]
        XCTAssertTrue(schedule.wait(for: \.isHittable, toEqual: true, timeout: 8))
        schedule.tap()
        let saved = app.buttons["Saved posts"]
        XCTAssertTrue(saved.wait(for: \.isHittable, toEqual: true, timeout: 8))
        saved.tap()
        let other = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", "Autumn class dates")).firstMatch
        XCTAssertTrue(other.waitForExistence(timeout: 8)); reveal(other, in: app); other.tap()
        XCTAssertTrue(app.textFields["caption-0"].waitForExistence(timeout: 8))
        XCTAssertEqual(app.textFields["caption-0"].value as? String, "Autumn classes are open for booking.")
        app.buttons["tab-Schedule"].tap(); app.buttons["Calendar"].tap()
        XCTAssertTrue(app.staticTexts["No posts scheduled this month."].waitForExistence(timeout: 8))
        XCTAssertFalse(app.alerts.firstMatch.exists, app.debugDescription)
    }
    func testDeletionRequiresPasswordAndConfirmationAndKeepsItsReceipt() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["tab-Account"].waitForExistence(timeout: 12)); app.buttons["tab-Account"].tap()
        let deletion = app.buttons["Delete account"]; reveal(deletion, in: app); deletion.tap()
        XCTAssertTrue(app.secureTextFields["Current password"].waitForExistence(timeout: 8))
        XCTAssertFalse(app.buttons["Delete my account"].isEnabled)
        XCTAssertTrue(app.textFields["Type DELETE to confirm"].exists)
        capture(app, "Native account deletion — explicit protected request")
        // Offline fixture only: this never contacts or deletes a real account.
        app.secureTextFields["Current password"].tap(); app.secureTextFields["Current password"].typeText("Synthetic-fixture-password")
        XCTAssertFalse(app.buttons["Delete my account"].isEnabled)
        app.textFields["Type DELETE to confirm"].tap(); app.textFields["Type DELETE to confirm"].typeText("DELETE")
        let submit = app.buttons["Delete my account"]; reveal(submit, in: app); submit.tap()
        XCTAssertTrue(app.buttons["deletion-receipt"].waitForExistence(timeout: 8), app.debugDescription)
        XCTAssertTrue(app.staticTexts["Your deletion request was received. Account access is closed; data erasure is still pending."].exists)
        XCTAssertFalse(app.secureTextFields["Current password"].exists)
        reveal(app.buttons["deletion-receipt"], in: app)
        assertTarget(app.buttons["deletion-receipt"], app: app)
        capture(app, "Native deletion — receipt available after sign-out")
        XCTAssertFalse(app.alerts.firstMatch.exists, app.debugDescription)
    }
    func testSixWeekCalendarAndReturnToStudioRemainResponsive() {
        let app = XCUIApplication()
        app.launchArguments = ["--native-fixture"]
        app.launch()
        XCTAssertTrue(app.buttons["tab-Schedule"].waitForExistence(timeout: 12))
        app.buttons["tab-Schedule"].tap()
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/London")!
        var target = Date(), monthsAhead = 0
        while monthsAhead < 12 {
            let start = calendar.dateInterval(of: .month, for: target)!.start
            let padding = (calendar.component(.weekday, from: start) - 2 + 7) % 7
            if padding + calendar.range(of: .day, in: .month, for: target)!.count > 35 { break }
            monthsAhead += 1
            target = calendar.date(byAdding: .month, value: 1, to: target)!
        }
        XCTAssertLessThan(monthsAhead, 12)
        for _ in 0..<monthsAhead {
            let month = app.staticTexts["schedule-month"]
            XCTAssertTrue(month.waitForExistence(timeout: 8))
            let previous = month.label
            app.buttons["Next month"].tap()
            let changed = expectation(for: NSPredicate(format: "label != %@", previous), evaluatedWith: month)
            wait(for: [changed], timeout: 8)
        }
        XCTAssertTrue(app.buttons["calendar-day-1"].waitForExistence(timeout: 8))
        XCTAssertTrue(app.buttons["calendar-day-28"].exists)
        capture(app, "Native Schedule — bounded month grid")
        app.buttons["Today"].tap()
        app.buttons["tab-Studio"].tap()
        XCTAssertTrue(app.textFields["post-composer"].waitForExistence(timeout: 8))
    }
    func testScheduleCanBeReviewedRescheduledAndCancelledExplicitly() {
        let app = XCUIApplication(); app.launchArguments = ["--native-fixture"]; app.launch()
        XCTAssertTrue(app.buttons["tab-Schedule"].waitForExistence(timeout: 12)); app.buttons["tab-Schedule"].tap()
        let manage = app.buttons["Manage schedule →"]
        XCTAssertTrue(manage.waitForExistence(timeout: 8))
        for _ in 0..<3 { if manage.isHittable { break }; app.swipeUp() }
        manage.tap()
        XCTAssertTrue(app.buttons["Save new time"].waitForExistence(timeout: 8))
        capture(app, "Native scheduled delivery — guarded editing")
        app.buttons["Save new time"].tap()
        XCTAssertTrue(manage.waitForExistence(timeout: 8)); manage.tap()
        XCTAssertTrue(app.buttons["Cancel scheduled post"].waitForExistence(timeout: 8)); app.buttons["Cancel scheduled post"].tap()
        XCTAssertTrue(app.buttons["Cancel delivery"].waitForExistence(timeout: 5)); app.buttons["Cancel delivery"].tap()
        XCTAssertTrue(app.staticTexts["No posts scheduled this month."].waitForExistence(timeout: 8))
        XCTAssertFalse(app.alerts.firstMatch.exists, app.debugDescription)
        XCTAssertEqual(app.webViews.count, 0)
    }
    func testFreshInstallHasClearSignInAndReadableBranding() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-fresh-install"]
        app.launch()
        // Sign-in is mounted behind the launch animation. Both conditions must
        // be true within the original readiness window, before taking evidence.
        let deadline = ProcessInfo.processInfo.systemUptime + 12
        XCTAssertTrue(app.buttons["continue-zova"].waitForExistence(timeout: 12))
        let remaining = max(0, deadline - ProcessInfo.processInfo.systemUptime)
        XCTAssertTrue(app.otherElements["zova-launch"].waitForNonExistence(timeout: remaining))
        XCTAssertTrue(app.staticTexts["Sign in"].exists)
        XCTAssertTrue(app.textFields["Email address"].exists)
        XCTAssertTrue(app.buttons["Create an account"].exists)
        XCTAssertTrue(app.buttons["Privacy"].exists)
        XCTAssertTrue(app.buttons["Terms"].exists)
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "Zova iPhone welcome"; screenshot.lifetime = .keepAlways
        add(screenshot)
        XCTAssertFalse(app.otherElements["zova-launch"].exists)
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(app.buttons["continue-zova"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.otherElements["zova-launch"].exists, "Resuming must not replay the launch sequence")
    }

    func testBrandedLaunchWaitsForDestinationThenRevealsIt() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-launch-screen"]
        app.launch()
        XCTAssertTrue(app.buttons["start-launch-test"].waitForExistence(timeout: 10))
        app.buttons["start-launch-test"].tap()
        XCTAssertTrue(app.otherElements["zova-launch"].waitForExistence(timeout: 2))
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "Zova branded launch portrait"; screenshot.lifetime = .keepAlways
        add(screenshot)
        XCTAssertTrue(app.staticTexts["launch-completed"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.otherElements["zova-launch"].exists)
    }

    func testReducedMotionLaunchStillReachesDestination() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-launch-screen", "--launch-reduce-motion"]
        app.launch()
        XCTAssertTrue(app.buttons["start-launch-test"].waitForExistence(timeout: 10))
        app.buttons["start-launch-test"].tap()
        XCTAssertTrue(app.otherElements["zova-launch"].waitForExistence(timeout: 2))
        XCTAssertTrue(app.staticTexts["launch-completed"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.otherElements["zova-launch"].exists)
    }

    func testSlowLaunchReleasesCoverWithoutHidingRecovery() {
        let app = XCUIApplication()
        app.launchArguments = ["--test-launch-screen", "--launch-never-ready"]
        XCUIDevice.shared.orientation = .landscapeLeft
        defer { XCUIDevice.shared.orientation = .portrait }
        app.launch()
        XCTAssertTrue(app.buttons["start-launch-test"].waitForExistence(timeout: 10))
        app.buttons["start-launch-test"].tap()
        XCTAssertTrue(app.otherElements["zova-launch"].waitForExistence(timeout: 2))
        // Full framebuffer avoids XCTest's stale application crop after rotation.
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Zova branded launch landscape"; screenshot.lifetime = .keepAlways
        add(screenshot)
        XCTAssertTrue(app.staticTexts["launch-completed"].waitForExistence(timeout: 12))
        XCTAssertFalse(app.otherElements["zova-launch"].exists)
    }
}
