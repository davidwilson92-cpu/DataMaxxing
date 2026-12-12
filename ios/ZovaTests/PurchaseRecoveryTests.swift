import XCTest
import StoreKit
@testable import Zova

final class PurchaseRecoveryTests: XCTestCase {
    @MainActor
    func testSlowPlansStopWithoutUnlockingCheckoutAndCanRetry() async throws {
        let catalogue = PurchaseCatalogue(timeout: .milliseconds(100))
        var loads = 0
        catalogue.configure {
            loads += 1
            if loads == 1 { try await Task.sleep(for: .seconds(10)) }
            return []
        }
        catalogue.invalidate()
        catalogue.refreshIfIdle()
        try await Task.sleep(for: .milliseconds(400))
        XCTAssertEqual(loads, 1)
        XCTAssertFalse(catalogue.loading)
        XCTAssertFalse(catalogue.canPurchase)
        XCTAssertTrue(catalogue.message.contains("timed out"))
        catalogue.refreshIfIdle()
        await catalogue.waitForRefresh()
        XCTAssertEqual(loads, 2)
        XCTAssertFalse(catalogue.stale)
        catalogue.stop()
    }

    func testOnlyUsableConnectionsAreOfferedToCampaigns() {
        let account = JSONValue.object(["connections": .array([
            .object(["platform": .string("x"), "status": .string("reconnect")]),
            .object(["platform": .string("facebook"), "status": .string("unavailable")]),
            .object(["platform": .string("instagram"), "status": .string("unchecked")])
        ])])
        XCTAssertEqual(ProductConnections.campaignPlatforms(account), Set(["instagram"]))
        XCTAssertTrue(ProductConnections.campaignPlatforms(.null).isEmpty)
    }

    func testUpdatesRunWhileCatchUpIsBlockedAndBothCancel() async {
        let listening = expectation(description: "Listener started")
        let catchingUp = expectation(description: "Catch-up started")
        let received = expectation(description: "Update handled while catch-up blocked")
        let catchUpCancelled = expectation(description: "Catch-up cancelled")
        let listenerEnded = expectation(description: "Listener ended")
        let (updates, continuation) = AsyncStream<Int>.makeStream()
        let runner = Task {
            await PurchaseRecovery.run(listen: {
                listening.fulfill()
                for await _ in updates { received.fulfill() }
                listenerEnded.fulfill()
            }, catchUp: {
                catchingUp.fulfill()
                do { try await Task.sleep(for: .seconds(60)) }
                catch { catchUpCancelled.fulfill() }
            })
        }
        await fulfillment(of: [listening, catchingUp], timeout: 2)
        continuation.yield(1)
        await fulfillment(of: [received], timeout: 2)
        runner.cancel()
        await runner.value
        await fulfillment(of: [catchUpCancelled, listenerEnded], timeout: 2)
    }

    @MainActor
    func testStorefrontInvalidatesImmediatelyAndDefersReloadUntilPurchaseEnds() async {
        let catalogue = PurchaseCatalogue()
        var loads = 0
        catalogue.configure { loads += 1; return [] }
        catalogue.storefrontChanged(country: "USA")
        await catalogue.waitForRefresh()
        let oldRevision = catalogue.offerRevision
        XCTAssertTrue(catalogue.begin(requireCatalogue: true, revision: oldRevision))
        catalogue.storefrontChanged(country: "GBR")
        XCTAssertTrue(catalogue.stale)
        XCTAssertFalse(catalogue.canPurchase)
        XCTAssertEqual(loads, 1)
        catalogue.end()
        await catalogue.waitForRefresh()
        XCTAssertEqual(loads, 2)
        XCTAssertEqual(catalogue.country, "GBR")
        XCTAssertTrue(catalogue.canPurchase)
        XCTAssertFalse(catalogue.begin(requireCatalogue: true, revision: oldRevision))
        XCTAssertTrue(catalogue.begin(requireCatalogue: true, revision: catalogue.offerRevision))
        catalogue.end(); catalogue.stop()
    }

    @MainActor
    func testSupersededSlowCatalogueCannotOverwriteLatestRefresh() async {
        let catalogue = PurchaseCatalogue()
        let firstStarted = expectation(description: "First request")
        let secondStarted = expectation(description: "Second request")
        var first: CheckedContinuation<[Product], Error>?
        var second: CheckedContinuation<[Product], Error>?
        var calls = 0
        catalogue.configure {
            calls += 1
            return try await withCheckedThrowingContinuation { continuation in
                if calls == 1 { first = continuation; firstStarted.fulfill() }
                else { second = continuation; secondStarted.fulfill() }
            }
        }
        catalogue.storefrontChanged(country: "USA")
        await fulfillment(of: [firstStarted], timeout: 2)
        catalogue.storefrontChanged(country: "GBR")
        await fulfillment(of: [secondStarted], timeout: 2)
        second?.resume(returning: [])
        await catalogue.waitForRefresh()
        XCTAssertTrue(catalogue.canPurchase)
        first?.resume(throwing: URLError(.notConnectedToInternet))
        await Task.yield()
        XCTAssertTrue(catalogue.canPurchase)
        XCTAssertEqual(catalogue.country, "GBR")
        XCTAssertFalse(catalogue.message.contains("Unable"))
        catalogue.stop()
    }

    @MainActor
    func testAlreadyStartedStoreKitPurchaseFreezesPendingCatalogueReplacement() async {
        let catalogue = PurchaseCatalogue()
        let replacementStarted = expectation(description: "Replacement started")
        var replacement: CheckedContinuation<[Product], Error>?
        var loads = 0
        catalogue.configure {
            loads += 1
            if loads == 2 {
                return try await withCheckedThrowingContinuation { continuation in
                    replacement = continuation; replacementStarted.fulfill()
                }
            }
            return []
        }
        catalogue.storefrontChanged(country: "USA")
        await catalogue.waitForRefresh()
        catalogue.storefrontChanged(country: "GBR")
        await fulfillment(of: [replacementStarted], timeout: 2)
        // Apple's view accepted the tap before SwiftUI disabled the stale offer.
        XCTAssertTrue(catalogue.begin(requireCatalogue: false))
        replacement?.resume(returning: [])
        await catalogue.waitForRefresh()
        XCTAssertTrue(catalogue.stale)
        XCTAssertTrue(catalogue.operating)
        XCTAssertFalse(catalogue.canPurchase)
        catalogue.end()
        await catalogue.waitForRefresh()
        XCTAssertEqual(loads, 3)
        XCTAssertTrue(catalogue.canPurchase)
        catalogue.stop()
    }

    @MainActor
    func testFailedRefreshBlocksNewPurchasesButAllowsRestore() async {
        let catalogue = PurchaseCatalogue()
        catalogue.configure { throw URLError(.notConnectedToInternet) }
        catalogue.storefrontChanged(country: "GBR")
        await catalogue.waitForRefresh()
        XCTAssertFalse(catalogue.begin(requireCatalogue: true))
        XCTAssertTrue(catalogue.begin(requireCatalogue: false))
        XCTAssertFalse(catalogue.begin(requireCatalogue: false))
        catalogue.end(); catalogue.stop()
    }
}
