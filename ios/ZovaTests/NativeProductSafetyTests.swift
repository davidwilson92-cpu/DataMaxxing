import XCTest
import UIKit
@testable import Zova

@MainActor
final class NativeProductSafetyTests: XCTestCase {
    func testPlanCardTargetsRequireAnEligibleDifferentApplePlan() {
        let now = Date(timeIntervalSince1970: 1000)
        for current in AppleSubscriptions.productIDs {
            let basic = current.contains(".basic.")
            for target in AppleSubscriptions.productIDs {
                let plan: JSONValue = .object([
                    "tier": .string(basic ? "basic" : "premium"), "provider": .string("apple"),
                    "status": .string("trialing"), "active": .bool(true), "expires": .integer(1001),
                    "product_id": .string(current), "billing_state": .string("active")
                ])
                let title = PlanActions.changeTitle(for: target, billing: plan, now: now)
                if target == current { XCTAssertNil(title) }
                else if basic != target.contains(".basic.") {
                    XCTAssertEqual(title, basic ? "Upgrade to Premium" : "Switch to Basic")
                } else {
                    XCTAssertEqual(title, target.hasSuffix(".annual") ? "Switch to annual billing" : "Switch to monthly billing")
                }
                let invalid: [(String, JSONValue)] = [
                    ("provider", .string("stripe")), ("provider", .string("qa-grant")),
                    ("billing_state", .string("grace_period")), ("purchase_pending", .bool(true)),
                    ("next_product_id", .string(target)), ("expires", .integer(1000)), ("active", .bool(false))
                ]
                for (key, value) in invalid {
                    var changed = plan
                    changed[key] = value
                    XCTAssertNil(PlanActions.changeTitle(for: target, billing: changed, now: now))
                }
                XCTAssertNil(PlanActions.changeTitle(for: "other", billing: plan, now: now))
            }
        }
    }

    func testOnlyRecognisedCurrentAppleSubscriptionsCanManage() {
        let now = Date(timeIntervalSince1970: 1000)
        var plan: JSONValue = .object([
            "active": .bool(true), "provider": .string("apple"), "status": .string("active"),
            "billing_state": .string("active"), "expires": .integer(1001), "renewing": .bool(false)
        ])
        for id in AppleSubscriptions.productIDs {
            plan["tier"] = .string(id.contains(".basic.") ? "basic" : "premium")
            plan["product_id"] = .string(id)
            XCTAssertEqual(PlanActions(plan, now: now), .manageApple)
            let invalid: [(String, JSONValue)] = [
                ("provider", .string("stripe")), ("provider", .string("qa-grant")),
                ("provider", .null), ("provider", .string("unknown")), ("active", .bool(false)),
                ("status", .string("temporary_access")), ("billing_state", .string("revoked")),
                ("billing_state", .string("expired")), ("billing_state", .string("billing_retry")),
                ("product_id", .string("unlisted")), ("expires", .integer(1000)), ("tier", .null)
            ]
            for (key, value) in invalid {
                var changed = plan
                changed[key] = value
                let actions = PlanActions(changed, now: now)
                XCTAssertFalse(actions.showsPrices, "\(key) on \(id) should not offer billing")
            }
        }
        plan["status"] = .string("trialing")
        XCTAssertEqual(PlanActions(plan, now: now), .manageApple)
        plan["status"] = .string("active")
        plan["billing_state"] = .string("grace_period")
        XCTAssertEqual(PlanActions(plan, now: now), .manageApple)
        plan = .object(["active": .bool(false), "status": .string("expired")])
        XCTAssertEqual(PlanActions(plan), .subscribe)
        plan["purchase_pending"] = .bool(true)
        XCTAssertEqual(PlanActions(plan), .recover)
        plan["purchase_pending"] = .bool(false)
        plan["status"] = .string("billing_retry")
        XCTAssertEqual(PlanActions(plan), .recover)
    }

    func testComparisonSharesOneProtectedVideoUntilItsLastPlayerCloses() async throws {
        let pool = ComparisonVideoDownloads()
        var calls = 0
        let download: @MainActor () async throws -> URL = {
            calls += 1
            await Task.yield()
            return try NativeMediaFiles.create(extension: "mp4")
        }
        let url: URL
        do {
            async let first = pool.file(for: 25, download: download)
            async let second = pool.file(for: 25, download: download)
            let (a, b) = try await (first, second)
            XCTAssertTrue(a === b)
            XCTAssertEqual(calls, 1)
            pool.clear()
            url = a.url
            XCTAssertTrue(FileManager.default.fileExists(atPath: b.url.path))
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
    }

    override func tearDown() { try? KeychainVault.clear(); NativeDraftRecovery.remove(owner: "1:0"); NativeMediaFiles.clear() }
    private func api() throws -> NativeAPI {
        NativeProductFixtures.reset(); NativeDraftRecovery.remove(owner: "1:0")
        NativeResumeState.saveBrand(0, user: 1); NativeResumeState.saveDraft(nil, user: 1, brand: 0); NativeResumeState.saveIntro(-1, user: 1)
        try KeychainVault.save(NativeTokens(access: String(repeating: "a", count: 64), refresh: String(repeating: "r", count: 64), expires: Date().addingTimeInterval(900)))
        let configuration = URLSessionConfiguration.ephemeral; configuration.protocolClasses = [ProductTestTransport.self]
        ProductTestTransport.respond = { request in
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0)
        }
        return NativeAPI(configuration: .bundled, transport: configuration)
    }
    func testResumePointersAreSeparatedByUserAndBrand() {
        NativeResumeState.saveBrand(4, user: 91001)
        NativeResumeState.saveDraft(88, user: 91001, brand: 4)
        NativeResumeState.saveDraft(99, user: 91001, brand: 5)
        XCTAssertEqual(NativeResumeState.brand(user: 91001), 4)
        XCTAssertEqual(NativeResumeState.draft(user: 91001, brand: 4), 88)
        XCTAssertEqual(NativeResumeState.draft(user: 91001, brand: 5), 99)
        XCTAssertEqual(NativeResumeState.draft(user: 91002, brand: 4), 0)
        NativeResumeState.saveDraft(nil, user: 91001, brand: 4)
        XCTAssertEqual(NativeResumeState.draft(user: 91001, brand: 4), 0)
    }
    func testSavedConversationReopensAfterRestart() async throws {
        let service = try api(), first = ProductStore(api: service)
        try await first.start()
        first.draft.composer = "A saved idea"; first.changed(); try await first.save()
        let id = first.draft.id
        let second = ProductStore(api: service)
        try await second.start()
        XCTAssertEqual(second.draft.id, id)
        XCTAssertEqual(second.draft.composer, "A saved idea")
        try await second.newPost()
        let third = ProductStore(api: service); try await third.start()
        XCTAssertNil(third.draft.id)
    }
    func testProductRequestsKeepDeviceTokensOutOfCookieTransport() async throws {
        let api = try api()
        let expected = expectation(description: "owned product request")
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/native/account" {
                XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
                XCTAssertEqual(request.value(forHTTPHeaderField: "Cookie"), "nova_session=ios.synthetic-fixture")
                XCTAssertEqual(request.value(forHTTPHeaderField: "Origin"), "https://zova-social.com")
                XCTAssertEqual(request.value(forHTTPHeaderField: "X-Zova-Brand"), "12")
                XCTAssertEqual(request.url?.host, "zova-social.com")
                expected.fulfill()
            }
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0)
        }
        _ = try await api.product("/api/native/account", brand: 12)
        await fulfillment(of: [expected], timeout: 3)
        do { _ = try await api.product("https://untrusted.example/steal"); XCTFail("External request accepted") }
        catch ZovaFailure.unsafeURL { }
    }
    func testScheduleFetchesIndependentListsConcurrently() async throws {
        let service = try api(), store = ProductStore(api: service)
        try await store.start()
        ProductTestTransport.respond = { request in
            let (status, value, headers) = NativeProductFixtures.response(request)
            let delayed = ["/api/drafts", "/api/schedules", "/api/native/schedule-summary"].contains(request.url?.path ?? "")
            return (status, try! value.encoded(), headers, delayed ? 0.3 : 0)
        }
        let sequentialStart = Date()
        _ = try await store.request("/api/drafts")
        _ = try await store.request("/api/schedules")
        _ = try await store.request("/api/native/schedule-summary")
        let sequential = Date().timeIntervalSince(sequentialStart)
        let parallelStart = Date()
        let result = try await store.loadSchedule(from: Date(), to: Date().addingTimeInterval(86400 * 30), includeDrafts: true)
        let parallel = Date().timeIntervalSince(parallelStart)
        print("ZOVA_PERFORMANCE schedule sequential_ms=\(sequential * 1000) parallel_ms=\(parallel * 1000)")
        XCTAssertLessThan(parallel, sequential * 0.8)
        XCTAssertEqual(result.summary["scheduled"].int, 1)
        XCTAssertFalse(result.rows.isEmpty)
        XCTAssertFalse(store.drafts.isEmpty)
    }

    func testSubscriptionRefreshSharesInFlightWorkWithoutCachingAccess() async throws {
        let service = try api(), store = ProductStore(api: service)
        try await store.start()
        var refreshes = 0, accounts = 0
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/native/subscription/refresh" {
                refreshes += 1
                return (200, try! JSONValue.object(["required": .bool(true), "active": .bool(refreshes == 1), "tier": .string("basic")]).encoded(), [:], 0.2)
            }
            if request.url?.path == "/api/native/account" { accounts += 1 }
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0)
        }
        async let first: Void = store.refreshSubscription()
        async let second: Void = store.refreshSubscription()
        try await first; try await second
        XCTAssertEqual(refreshes, 1); XCTAssertEqual(accounts, 0)
        XCTAssertTrue(store.account["billing"]["active"].bool)
        XCTAssertFalse(store.name.isEmpty)
        try await store.refreshSubscription()
        XCTAssertEqual(refreshes, 2)
        XCTAssertFalse(store.account["billing"]["active"].bool, "A later refresh must get new authority, not cached access")
    }

    func testSubscriptionRefreshCannotRepopulateSignedOutAccount() async throws {
        let service = try api(), store = ProductStore(api: service)
        try await store.start()
        ProductTestTransport.respond = { _ in
            (200, try! JSONValue.object(["required": .bool(true), "active": .bool(true)]).encoded(), [:], 0.15)
        }
        let task = Task { try await store.refreshSubscription() }
        try await Task.sleep(for: .milliseconds(30))
        store.clear()
        do { try await task.value; XCTFail("Old account accepted") } catch { }
        XCTAssertTrue(store.account.isNull)
    }

    func testCompletedIntroductionDoesNotAddALaunchRequest() async throws {
        let service = try api(), store = ProductStore(api: service)
        var introductions = 0
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/studio/intro/claim" { introductions += 1 }
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0)
        }
        try await store.start()
        XCTAssertEqual(introductions, 0)
        XCTAssertFalse(store.showIntro)
    }

    func testCampaignAndSubscriptionLatencyAgainstPreviousRequestPattern() async throws {
        let service = try api(), store = ProductStore(api: service)
        try await store.start()
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/native/subscription/refresh" {
                return (200, try! JSONValue.object(["required": .bool(true), "active": .bool(true), "tier": .string("basic")]).encoded(), [:], 0.12)
            }
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0.12)
        }
        var campaignBefore = [Double](), campaignAfter = [Double]()
        var billingBefore = [Double](), billingAfter = [Double]()
        for _ in 0..<10 {
            var start = Date()
            _ = try await store.request("/api/campaigns")
            _ = try await store.request("/api/campaign-brief")
            campaignBefore.append(Date().timeIntervalSince(start)*1000)
            start = Date()
            let overview = try await store.campaignOverview()
            XCTAssertFalse(overview.campaigns.isEmpty)
            campaignAfter.append(Date().timeIntervalSince(start)*1000)
            start = Date()
            // The previous two foreground handlers could overlap. Compare two
            // concurrent refresh+account chains with the shared refresh, rather
            // than exaggerating latency by serialising all four old requests.
            @MainActor func previousRefresh() async throws {
                _ = try await store.request("/api/native/subscription/refresh", method: "POST", body: .object([:]))
                try await store.reloadAccount()
            }
            async let previousA: Void = previousRefresh()
            async let previousB: Void = previousRefresh()
            try await previousA; try await previousB
            billingBefore.append(Date().timeIntervalSince(start)*1000)
            start = Date()
            async let a: Void = store.refreshSubscription()
            async let b: Void = store.refreshSubscription()
            try await a; try await b
            billingAfter.append(Date().timeIntervalSince(start)*1000)
        }
        print("ZOVA_PERFORMANCE controlled_120ms_transport campaign_before=\(campaignBefore) campaign_after=\(campaignAfter) billing_before=\(billingBefore) billing_after=\(billingAfter)")
        XCTAssertLessThan(campaignAfter.reduce(0,+), campaignBefore.reduce(0,+)*0.7)
        XCTAssertLessThan(billingAfter.reduce(0,+), billingBefore.reduce(0,+)*0.7)
    }

    func testPaidAccountRequiresExplicitAccessAndAnUnexpiredTier() throws {
        var billing: JSONValue = .object(["required": .bool(true), "active": .bool(true)])
        XCTAssertThrowsError(try NativeAccountPolicy.checkedBilling(.null, paid: true))
        XCTAssertThrowsError(try NativeAccountPolicy.checkedBilling(.object(["required": .bool(true)]), paid: true))
        XCTAssertThrowsError(try NativeAccountPolicy.checkedBilling(billing, paid: true))
        billing["tier"] = .string("premium")
        billing["expires"] = .integer(1)
        XCTAssertFalse(try NativeAccountPolicy.checkedBilling(billing, paid: true)["active"].bool)
        billing["expires"] = .integer(Int(Date().timeIntervalSince1970) + 3600)
        XCTAssertEqual(try NativeAccountPolicy.checkedBilling(billing, paid: true), billing)
        billing["required"] = .bool(false)
        XCTAssertThrowsError(try NativeAccountPolicy.checkedBilling(billing, paid: true))
    }

    func testWrongIdentityOrFailedBrandSwitchCannotMixWorkspaces() async throws {
        let store = ProductStore(api: try api())
        try await store.start()
        let original = store.account
        var other = original
        other["profile"]["id"] = .integer(123)
        for invalid in [JSONValue.object([:]), other] {
            ProductTestTransport.respond = { _ in (200, try! invalid.encoded(), [:], 0) }
            do { try await store.reloadAccount(); XCTFail("Accepted another profile") }
            catch ZovaFailure.invalidResponse { }
            XCTAssertEqual(store.account, original)
        }
        // A proxy returning the original brand to a switch request is unsafe.
        ProductTestTransport.respond = { _ in (200, try! original.encoded(), [:], 0) }
        do { try await store.switchBrand(3); XCTFail("Accepted mismatched brand") }
        catch ZovaFailure.invalidResponse { }
        XCTAssertEqual(store.brand, 0)
        XCTAssertEqual(NativeResumeState.brand(user: 1), 0)
        XCTAssertEqual(store.account, original)
    }

    func testRenewalCannotResetStudioSelectionOrDraft() async throws {
        let store = ProductStore(api: try api())
        try await store.start()
        store.draft.selected = ["x"]
        store.draft.composer = "Working on this idea"
        store.account["billing"] = .object(["native_purchases": .bool(true),
            "account_token": .string(UUID().uuidString), "active": .bool(true)])
        let before = store.draft
        let purchases = try XCTUnwrap(store.applePurchases)
        let snapshot = store.account
        ProductTestTransport.respond = { request in
            let value: JSONValue = request.url?.path == "/api/native/account" ? snapshot : .object([:])
            return (200, try! value.encoded(), [:], 0)
        }
        try await purchases.deliver("synthetic")
        XCTAssertEqual(store.draft, before)
    }

    func testDelayedAppleDeliveryAfterSignOutMakesNoRequest() async throws {
        let store = ProductStore(api: try api())
        try await store.start()
        store.account["billing"] = .object(["native_purchases": .bool(true), "account_token": .string(UUID().uuidString)])
        let previous = try XCTUnwrap(store.applePurchases)
        store.clear()
        ProductTestTransport.respond = { _ in
            XCTFail("Stale StoreKit result reached the transport")
            return (400, Data(), [:], 0)
        }
        do { try await previous.deliver("synthetic"); XCTFail("Accepted a stale transaction") }
        catch AppleSubscriptions.PurchaseError.differentAccount { }
        XCTAssertTrue(store.account.isNull)
    }

    func testBillingFailuresOfferRecoveryWithoutPrivateFrameworkDetails() {
        let internalError = NSError(domain: "SKInternalErrorDomain", code: 21)
        for stage in [AppleSubscriptions.Stage.storeSync, .purchasePresentation, .delivery] {
            let text = PaidPlanChooser.customerMessage(for: internalError, stage: stage)
            XCTAssertFalse(text.contains("SKInternal"))
            XCTAssertTrue(text.contains("Restore purchases"))
        }
        XCTAssertTrue(PaidPlanChooser.customerMessage(for: AppleSubscriptions.PurchaseError.differentAccount,
                                                      stage: .delivery).contains("another Zova account"))
    }

    func testMalformedRefreshCannotRemovePaywallOrReplaceBilling() async throws {
        let service = try api(), store = ProductStore(api: service)
        try await store.start()
        let retained: JSONValue = .object(["required": .bool(true), "active": .bool(false)])
        store.account["billing"] = retained
        let malformedValues: [JSONValue] = [.null, .object(["ready": .bool(true)]),
            .object(["required": .bool(true), "active": .string("yes")]),
            .object(["required": .bool(false), "active": .bool(true)])]
        for malformed in malformedValues {
            ProductTestTransport.respond = { _ in (200, try! malformed.encoded(), [:], 0) }
            do { try await store.refreshSubscription(); XCTFail("Invalid billing accepted") }
            catch ZovaFailure.invalidResponse { }
            XCTAssertEqual(store.account["billing"], retained)
        }
    }

    func testCampaignDowngradeCancelsQueuedBriefWrite() async throws {
        let store = ProductStore(api: try api())
        try await store.start()
        ProductTestTransport.respond = { _ in
            XCTFail("A queued campaign mutation survived the downgrade")
            return (402, Data(), [:], 0)
        }
        let writer = CampaignBriefWriter()
        writer.queue(.object(["name": .string("Unsent idea")]), store: store)
        writer.cancelPending()
        try await Task.sleep(for: .milliseconds(700))
        XCTAssertTrue(writer.note.isEmpty)
    }

    func testParallelCampaignReadRetainsHistoryForBasic() async throws {
        let service = try api(), store = ProductStore(api: service)
        try await store.start()
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/campaign-brief" { return (402, Data("{}".utf8), [:], 0) }
            if request.url?.path == "/api/campaigns" { XCTAssertEqual(request.url?.query, "limit=20") }
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0.05)
        }
        let overview = try await store.campaignOverview()
        XCTAssertTrue(overview.locked)
        XCTAssertFalse(overview.campaigns.isEmpty)
        XCTAssertTrue(overview.brief.isNull)
    }
    func testServerFailureDoesNotReplayPublish() async throws {
        let api = try api(); let once = expectation(description: "one publication attempt"); once.assertForOverFulfill = true
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/publish" { once.fulfill(); return (502, Data("{}".utf8), [:], 0) }
            let (status, value, headers) = NativeProductFixtures.response(request); return (status, try! value.encoded(), headers, 0)
        }
        do { _ = try await api.product("/api/publish", method: "POST", body: .object(["review_token": .string("synthetic")])) ; XCTFail("Expected failure") }
        catch let issue as ProductError { XCTAssertEqual(issue.status, 502) }
        await fulfillment(of: [once], timeout: 3)
    }
    func testNewSignInCannotReusePreviousUsersProductCookie() async throws {
        let api = try api()
        var cookieGeneration = 0
        var productCookies: [String] = []
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/v1/auth/token" {
                let pair = JSONValue.object(["access_token": .string(String(repeating: "b", count: 64)), "refresh_token": .string(String(repeating: "s", count: 64)), "expires_in": .integer(900), "token_type": .string("Bearer")])
                return (200, try! pair.encoded(), [:], 0)
            }
            if request.url?.path == "/api/v1/native-web-session" {
                cookieGeneration += 1
                return (200, Data("{\"destination\":\"/studio\"}".utf8), ["Set-Cookie": "nova_session=ios.owner-\(cookieGeneration); Path=/; Max-Age=900; Secure; HttpOnly; SameSite=Lax"], 0)
            }
            if request.url?.path == "/api/native/account" { productCookies.append(request.value(forHTTPHeaderField: "Cookie") ?? "") }
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0)
        }
        _ = try await api.product("/api/native/account")
        try await api.exchange(code: String(repeating: "c", count: 43), verifier: String(repeating: "v", count: 64))
        _ = try await api.product("/api/native/account")
        XCTAssertEqual(productCookies, ["nova_session=ios.owner-1", "nova_session=ios.owner-2"])
    }
    func testSignOutResetsBrandAndPrivatePresentationState() throws {
        let store = ProductStore(api: try api())
        store.brand = 12; store.selectedTab = 3; store.needsConsent = true; store.showIntro = true
        store.moreDrafts = true; store.error = "Previous account detail"; store.reviewMode = "schedule"
        store.clear()
        XCTAssertEqual(store.brand, 0); XCTAssertEqual(store.selectedTab, 0)
        XCTAssertFalse(store.needsConsent); XCTAssertFalse(store.showIntro); XCTAssertFalse(store.moreDrafts)
        XCTAssertNil(store.error); XCTAssertEqual(store.reviewMode, "publish")
    }
    func testAccountFormCannotReportSuccessAfterLoginRedirectOrValidationError() async throws {
        let api = try api()
        for target in ["/login?next=/account", "/account?error=current_password", "https://untrusted.example/"] {
            ProductTestTransport.respond = { request in
                if request.url?.path == "/account/password" { return (303, Data(), ["Location": target], 0) }
                let (status, value, headers) = NativeProductFixtures.response(request)
                return (status, try! value.encoded(), headers, 0)
            }
            do {
                _ = try await api.form("/account/password", fields: ["current_password": "synthetic-only"])
                XCTFail("Unsafe or failed redirect was reported as saved")
            } catch { }
        }
    }
    func testLateProductResponseCannotRepopulateSignedOutAccount() async throws {
        let api = try api(), store = ProductStore(api: api), started = expectation(description: "account requested")
        ProductTestTransport.respond = { request in
            let (status, value, headers) = NativeProductFixtures.response(request)
            if request.url?.path == "/api/native/account" { started.fulfill(); return (status, try! value.encoded(), headers, 0.2) }
            return (status, try! value.encoded(), headers, 0)
        }
        let pending = Task { try await store.reloadAccount() }
        await fulfillment(of: [started], timeout: 3)
        store.clear(); await api.forget()
        do { try await pending.value; XCTFail("Stale account accepted") } catch { }
        XCTAssertTrue(store.account.isNull); XCTAssertNil(try KeychainVault.load())
    }
    func testOptionalIntroFailureDoesNotBlockAuthenticatedStudio() async throws {
        let store = ProductStore(api: try api())
        ProductTestTransport.respond = { request in
            if request.url?.path == "/api/studio/intro/claim" { return (503, Data(), [:], 0) }
            let (status, value, headers) = NativeProductFixtures.response(request)
            return (status, try! value.encoded(), headers, 0)
        }
        try await store.start()
        XCTAssertEqual(store.account["profile"]["id"].int, 1)
        XCTAssertFalse(store.showIntro); XCTAssertEqual(store.draft.selected, ["instagram"])
        store.clear()
    }
    func testFailedSaveBlocksNavigationAndRetainsRecovery() async throws {
        let api = try api(), store = ProductStore(api: api)
        try await store.start(); try await store.openDraft(24)
        store.draft.composer = "Keep this idea"; store.changed()
        ProductTestTransport.respond = { request in
            if request.httpMethod == "PATCH" { return (409, Data("{\"detail\":\"Draft changed elsewhere\"}".utf8), [:], 0) }
            let (status, value, headers) = NativeProductFixtures.response(request); return (status, try! value.encoded(), headers, 0)
        }
        do { try await store.newPost(); XCTFail("Navigation must stop on conflict") } catch { }
        XCTAssertEqual(store.draft.id, 24); XCTAssertEqual(store.draft.composer, "Keep this idea")
        XCTAssertEqual(NativeDraftRecovery.load(owner: "1:0")["workspace"]["composer"].string, "Keep this idea")
        store.clear()
    }
    func testSendingPersistsTranscriptAndEditableCaptionWithoutPublication() async throws {
        let api = try api(), store = ProductStore(api: api)
        try await store.start(); store.draft.composer = "A useful pottery tip"; store.changed()
        await store.perform { try await store.send() }
        XCTAssertNil(store.error); XCTAssertTrue(store.draft.composer.isEmpty)
        XCTAssertEqual(store.draft.conversation.first?["content"].string, "A useful pottery tip")
        XCTAssertFalse(store.caption("instagram").isEmpty); XCTAssertTrue(store.draft.editable)
        let id = try XCTUnwrap(store.draft.id); try await store.openDraft(id)
        XCTAssertFalse(store.caption("instagram").isEmpty); XCTAssertTrue(store.draft.composer.isEmpty)
        store.clear()
    }
    func testFollowUpDoesNotRepeatSentAttachmentOrLoseItFromPost() async throws {
        let store = ProductStore(api: try api())
        try await store.start()
        store.draft.workspace["media"] = .array([.object(["id": .integer(4), "kind": .string("video"), "filename": .string("synthetic.mp4")])])
        store.draft.workspace["media_asset_ids"] = .array([.integer(4)])
        store.draft.composer = "A pottery tip"; store.changed()
        await store.perform { try await store.send() }
        XCTAssertNil(store.error); XCTAssertTrue(store.draft.unsentMedia.isEmpty)
        store.draft.composer = "Make it shorter"; store.changed()
        await store.perform { try await store.send() }
        XCTAssertNil(store.error)
        XCTAssertEqual(store.draft.conversation.count, 2)
        XCTAssertEqual(store.draft.conversation[0]["media_asset_ids"], .array([.integer(4)]))
        XCTAssertTrue(store.draft.conversation[1]["media"].array.isEmpty)
        XCTAssertEqual(store.draft.mediaIDs, .array([.integer(4)]))
        store.clear()
    }
    func testSendDuringBackgroundSaveWaitsForRevisionAndRunsOnce() async throws {
        let api = try api(), store = ProductStore(api: api)
        let saving = expectation(description: "autosave started"), generated = expectation(description: "one generation")
        generated.assertForOverFulfill = true
        try await store.start()
        ProductTestTransport.respond = { request in
            let (status, value, headers) = NativeProductFixtures.response(request)
            if request.httpMethod == "PATCH", value["workspace"]["composer"].string == "An idea" {
                saving.fulfill(); return (status, try! value.encoded(), headers, 0.2)
            }
            if request.url?.path == "/api/ai/generate" { generated.fulfill() }
            return (status, try! value.encoded(), headers, 0)
        }
        store.draft.composer = "An idea"; store.changed()
        await fulfillment(of: [saving], timeout: 3)
        XCTAssertTrue(store.backgroundSaving)
        await store.perform { try await store.send() }
        await fulfillment(of: [generated], timeout: 3)
        XCTAssertNil(store.error); XCTAssertTrue(store.draft.composer.isEmpty)
        XCTAssertFalse(store.draft.variants.object.isEmpty)
        XCTAssertEqual(store.draft.conversation.filter { $0["role"].string == "user" }.count, 1)
        store.clear()
    }
    func testTypingDuringBackgroundSaveRetainsNewestTextAndDoesNotCancelPatch() async throws {
        let api = try api(), store = ProductStore(api: api), saving = expectation(description: "debounced PATCH started")
        try await store.start()
        ProductTestTransport.respond = { request in
            let (status, value, headers) = NativeProductFixtures.response(request)
            if request.httpMethod == "PATCH" { saving.fulfill(); return (status, try! value.encoded(), headers, 0.2) }
            return (status, try! value.encoded(), headers, 0)
        }
        store.draft.composer = "First words"; store.changed()
        await fulfillment(of: [saving], timeout: 3)
        XCTAssertTrue(store.backgroundSaving)
        store.draft.composer = "First words and the next sentence"; store.changed()
        try await Task.sleep(for: .milliseconds(350))
        XCTAssertNil(store.error); XCTAssertEqual(store.draft.composer, "First words and the next sentence")
        XCTAssertTrue(store.dirty)
        ProductTestTransport.respond = { request in
            let (status, value, headers) = NativeProductFixtures.response(request); return (status, try! value.encoded(), headers, 0)
        }
        await store.perform { try await store.save() }
        XCTAssertNil(store.error); XCTAssertFalse(store.dirty)
        let saved = try await store.savedVersion()
        XCTAssertEqual(saved.composer, "First words and the next sentence")
        store.clear()
    }
    func testConflictingCurrentDraftCanRecoverAsNewWithoutRetryingOriginal() async throws {
        let api = try api(), store = ProductStore(api: api)
        try await store.start(); try await store.openDraft(24)
        store.draft.revision = 0; store.draft.composer = "Local conflict"; store.changed()
        store.recovery = NativeDraftRecovery.load(owner: "1:0")
        try await store.restoreRecovery(asNew: true)
        XCTAssertNotEqual(store.draft.id, 24); XCTAssertEqual(store.draft.composer, "Local conflict")
        let original = try await store.request("/api/drafts/24")
        XCTAssertEqual(original["revision"].int, 1); XCTAssertEqual(original["workspace"]["composer"].string, "")
        store.clear()
    }
    func testSignOutRemovesAllBrandsLocalRecoveryOnlyForThatUser() throws {
        var draft = ProductDraft(); draft.composer = "Synthetic private work"
        for owner in ["1:0", "1:12", "2:0"] { try NativeDraftRecovery.save(draft, owner: owner) }
        defer { NativeDraftRecovery.removeUser(2) }
        NativeDraftRecovery.removeUser(1)
        XCTAssertTrue(NativeDraftRecovery.load(owner: "1:0").isNull)
        XCTAssertTrue(NativeDraftRecovery.load(owner: "1:12").isNull)
        XCTAssertFalse(NativeDraftRecovery.load(owner: "2:0").isNull)
    }
    func testExpiredLoginLocksUIButKeepsUnsavedDraftForSameOwner() async throws {
        let store = ProductStore(api: try api())
        try await store.start()
        store.draft.composer = "An idea written just before the session expired"; store.changed()
        store.clear(preserveRecovery: true)
        XCTAssertTrue(store.account.isNull); XCTAssertTrue(store.draft.composer.isEmpty)
        XCTAssertFalse(NativeDraftRecovery.load(owner: "1:0").isNull)
        XCTAssertTrue(NativeDraftRecovery.load(owner: "2:0").isNull)
        try await store.start(); try await store.restoreRecovery(asNew: true)
        XCTAssertEqual(store.draft.composer, "An idea written just before the session expired")
        store.clear(); XCTAssertTrue(NativeDraftRecovery.load(owner: "1:0").isNull)
    }
    func testAttachmentSelectionRejectsMixedMediaBeforeAnyUpload() throws {
        let store = ProductStore(api: try api())
        XCTAssertNoThrow(try store.validateAttachments(Array(repeating: "image/jpeg", count: 10)))
        XCTAssertThrowsError(try store.validateAttachments(Array(repeating: "image/jpeg", count: 11)))
        XCTAssertThrowsError(try store.validateAttachments(["video/mp4", "image/jpeg"]))
        store.draft.workspace["media"] = .array([.object(["id": .integer(1), "kind": .string("video")])])
        XCTAssertThrowsError(try store.validateAttachments(["image/jpeg"]))
    }
    func testRecoveryCannotOverwriteChangedServerDraft() async throws {
        let api = try api(), store = ProductStore(api: api)
        try await store.start()
        var old = ProductDraft(NativeProductFixtures.draft(24)); old.revision = 0; old.composer = "Recover separately"
        try NativeDraftRecovery.save(old, owner: "1:0"); store.recovery = NativeDraftRecovery.load(owner: "1:0")
        do { try await store.restoreRecovery(); XCTFail("Stale recovery must not overwrite") } catch { }
        XCTAssertFalse(store.recovery.isNull)
        try await store.restoreRecovery(asNew: true)
        XCTAssertNotEqual(store.draft.id, 24); XCTAssertEqual(store.draft.composer, "Recover separately")
        XCTAssertTrue(NativeDraftRecovery.load(owner: "another-user:0").isNull)
        store.clear()
    }
    func testFileBackedMultipartAndCleanupCannotDeleteUnownedFile() throws {
        let source = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".mp4")
        let original = Data(repeating: 17, count: 130_000); try original.write(to: source)
        defer { try? FileManager.default.removeItem(at: source) }
        let body = try NativeMediaFiles.multipart(file: source, filename: "clip\"\r\n.mp4", mime: "video/mp4", boundary: "test-boundary")
        let data = try Data(contentsOf: body)
        XCTAssertNotNil(data.range(of: original)); XCTAssertTrue(String(decoding: data.prefix(150), as: UTF8.self).contains("filename=\"clip.mp4\""))
        NativeMediaFiles.remove(source); XCTAssertTrue(FileManager.default.fileExists(atPath: source.path))
        NativeMediaFiles.remove(body); XCTAssertFalse(FileManager.default.fileExists(atPath: body.path))
        let ownedCopy = try NativeMediaFiles.copyOwned(source, extension: "mp4")
        XCTAssertEqual(try Data(contentsOf: ownedCopy), original)
        NativeMediaFiles.clear()
        XCTAssertFalse(FileManager.default.fileExists(atPath: ownedCopy.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: source.path))
    }
    func testAttachmentConversionProducesReadableJPEGWithoutDeletingSource() throws {
        let file = try NativeMediaFiles.create(extension: "png")
        let format = UIGraphicsImageRendererFormat(); format.scale = 1
        let image = UIGraphicsImageRenderer(size: CGSize(width: 80, height: 40), format: format).image { context in
            UIColor.purple.setFill(); context.fill(CGRect(x: 0, y: 0, width: 80, height: 40))
        }
        try XCTUnwrap(image.pngData()).write(to: file)
        defer { NativeMediaFiles.remove(file) }
        let converted = try NativeMediaFiles.compatibleImage(file)
        defer { NativeMediaFiles.remove(converted) }
        XCTAssertEqual(converted.pathExtension, "jpg")
        let bytes = try Data(contentsOf: converted)
        XCTAssertEqual(Array(bytes.prefix(2)), [0xff, 0xd8])
        XCTAssertEqual(try XCTUnwrap(UIImage(data: bytes)).size, CGSize(width: 80, height: 40))
        XCTAssertTrue(FileManager.default.fileExists(atPath: file.path))
    }
    func testOversizedPhotoIsRejectedAndMultipartTemporaryFileIsRemoved() throws {
        let file = try NativeMediaFiles.create(extension: "jpg")
        defer { NativeMediaFiles.remove(file) }
        try Data(repeating: 1, count: 15 * 1024 * 1024 + 1).write(to: file)
        let before = try FileManager.default.contentsOfDirectory(atPath: NativeMediaFiles.directory.path)
        XCTAssertThrowsError(try NativeMediaFiles.multipart(file: file, filename: "large.jpg", mime: "image/jpeg", boundary: "test-boundary"))
        XCTAssertEqual(Set(before), Set(try FileManager.default.contentsOfDirectory(atPath: NativeMediaFiles.directory.path)))
    }
}

private final class ProductTestTransport: URLProtocol {
    static var respond: ((URLRequest) -> (Int, Data, [String: String], Double))!
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let (status, bytes, headers, delay) = Self.respond(request)
        DispatchQueue.global().asyncAfter(deadline: .now() + delay) { [self] in
            client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: ["Content-Type":"application/json"].merging(headers) { _, new in new })!, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: bytes); client?.urlProtocolDidFinishLoading(self)
        }
    }
    override func stopLoading() { }
}
