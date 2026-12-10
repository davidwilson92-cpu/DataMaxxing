import XCTest
@testable import Zova

final class PurchaseCheckHistoryTests: XCTestCase {
    func testRepeatedRefreshPreservesInitialProbeAndCountsAttempts() {
        var history = PurchaseCheckHistory()
        history.append("initial installation", key: "initial", initialProbe: true)
        for second in 0..<12 {
            history.append("refresh error14", key: "refresh14", at: Date(timeIntervalSince1970: Double(second)))
        }
        XCTAssertEqual(history.initial, "initial installation")
        XCTAssertEqual(history.entries.count, 1)
        XCTAssertEqual(history.entries[0].count, 12)
        XCTAssertTrue(history.report.contains("Identical completed attempts: 12"))
        XCTAssertTrue(history.report.contains("First: 1970-01-01T00:00:00Z"))
        XCTAssertTrue(history.report.contains("Last: 1970-01-01T00:00:11Z"))
        history.append("verified", key: "refreshVerified")
        XCTAssertEqual(history.entries.count, 2)
    }

    func testDistinctEventBoundDoesNotEvictInitialProbe() {
        var history = PurchaseCheckHistory()
        history.append("initial", key: "initial", initialProbe: true)
        for event in 0..<20 { history.append("event\(event)", key: "\(event)") }
        XCTAssertEqual(history.entries.count, 8)
        XCTAssertEqual(history.initial, "initial")
        XCTAssertEqual(history.entries.first?.report, "event12")
    }

    func testInstallationReportContainsOnlyOneErrorAndKeepsOrigin() {
        let report = PurchaseSupportDetails.report(stage: .appInstallationRefresh, error: nil,
            productID: nil, currency: nil, storefront: "USA", canMakePayments: true,
            version: "1.0.1", build: "37", os: "test", presentation: "Apple installation refresh",
            recordedCodes: ["StoreKitError.systemError", "SKInternalErrorDomain:14"])
        XCTAssertEqual(report.components(separatedBy: "Errors:").count, 2)
        XCTAssertFalse(report.contains("none returned"))
        XCTAssertTrue(report.contains("SKInternalErrorDomain:14"))
        XCTAssertTrue(report.contains("Presentation: Apple installation refresh"))
    }
}
