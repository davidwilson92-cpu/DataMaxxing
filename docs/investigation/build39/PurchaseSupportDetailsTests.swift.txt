import StoreKit
import XCTest
@testable import Zova

final class PurchaseSupportDetailsTests: XCTestCase {
    func testInstallationFailureCannotLeakReceiptOrAccount() {
        let error = NSError(domain: "SKInternalErrorDomain", code: 21, userInfo: [
            NSLocalizedDescriptionKey: "private@example.com signed-receipt", "token": UUID().uuidString])
        let check = PurchaseInstallationCheck.failure(error, status: "unavailable")
        XCTAssertTrue(check.canRefresh)
        XCTAssertEqual(check.summary, "Apple installation: unavailable")
        XCTAssertEqual(check.codes, ["SKInternalErrorDomain:21"])
    }

    func testPurchaseChecksAreRestrictedToIsolatedStaging() throws {
        for address in ["https://zova-social.com", "http://zova-social-paid-staging.onrender.com", "https://zova-social-paid-staging.onrender.com.example.com"] {
            XCTAssertFalse(PurchaseInstallationCheck.enabled(server: try XCTUnwrap(URL(string: address))))
        }
        XCTAssertTrue(PurchaseInstallationCheck.enabled(server: try XCTUnwrap(URL(string: "https://zova-social-paid-staging.onrender.com"))))
    }

    func testWrappedStoreKitErrorPreservesOnlyCodes() {
        let server = NSError(domain: "ASDServerErrorDomain", code: 3504, userInfo: [
            NSLocalizedDescriptionKey: "private@example.com secret-token",
            "receipt": "private-receipt", "url": "https://example.com/?secret=private"])
        let internalError = NSError(domain: "SKInternalErrorDomain", code: 21,
                                    userInfo: [NSUnderlyingErrorKey: server])
        let error = StoreKitError.systemError(internalError)
        XCTAssertEqual(PurchaseSupportDetails.errorCodes(error), [
            "StoreKitError.systemError", "SKInternalErrorDomain:21", "ASDServerErrorDomain:3504"])
        let report = PurchaseSupportDetails.report(stage: .storeSync, error: error,
            productID: nil, currency: "USD", storefront: "GBR", canMakePayments: true,
            version: "1.0.1", build: "35", os: "26.2.1")
        XCTAssertTrue(report.contains("Step: storeSync"))
        XCTAssertTrue(report.contains("Storefront: GBR"))
        XCTAssertTrue(report.contains("Currency: USD"))
        XCTAssertTrue(report.contains("Purchases allowed: true"))
        for secret in ["private", "example.com", "receipt", "secret-token"] {
            XCTAssertFalse(report.contains(secret))
        }
    }

    func testUnknownDomainsCannotLeakAccountDataAndErrorDepthIsBounded() {
        var error = NSError(domain: "private@example.com", code: 7)
        for _ in 0..<20 {
            error = NSError(domain: "SKErrorDomain", code: 0, userInfo: [NSUnderlyingErrorKey: error])
        }
        XCTAssertEqual(PurchaseSupportDetails.errorCodes(error).count, 8)
        XCTAssertEqual(PurchaseSupportDetails.errorCodes(NSError(domain: "private@example.com", code: 7)), ["OtherError:7"])
    }

    func testCancellationDoesNotInventAnUnderlyingErrorOrPurchaseSuccess() {
        let report = PurchaseSupportDetails.report(stage: .cancelled, error: nil,
            productID: AppleSubscriptions.productIDs[0], currency: "USD", storefront: nil,
            canMakePayments: true, version: "1.0.1", build: "35", os: "26.2.1")
        XCTAssertTrue(report.contains("Step: cancelled"))
        XCTAssertTrue(report.contains("Errors: none returned"))
        XCTAssertTrue(report.contains("Storefront: unavailable"))
        XCTAssertFalse(report.contains("confirmed"))
    }

    func testWrappedNetworkErrorRetainsCodeWithoutFailingURL() {
        let error = StoreKitError.networkError(URLError(.notConnectedToInternet,
            userInfo: [NSURLErrorFailingURLStringErrorKey: "https://example.com/?token=private"]))
        XCTAssertEqual(PurchaseSupportDetails.errorCodes(error), ["StoreKitError.networkError", "NSURLErrorDomain:-1009"])
    }
}
