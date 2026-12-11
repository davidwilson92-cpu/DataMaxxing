import XCTest
import StoreKit
@testable import Zova

final class PurchaseControlTests: XCTestCase {
    func testControlHistoryRetainsPriorLaunchEvidence() throws {
        var history = PurchaseCheckHistory()
        history.append("Original failed purchase", key: "purchase")
        var restored = try JSONDecoder().decode(PurchaseCheckHistory.self, from: JSONEncoder().encode(history))
        restored.append("Separate HTTPS result", key: "connection")
        XCTAssertTrue(restored.report.contains("Original failed purchase"))
        XCTAssertTrue(restored.report.contains("Separate HTTPS result"))
    }

    func testControlRequiresExplicitBuildSettingAndExactStagingHost() throws {
        let staging = try XCTUnwrap(URL(string: "https://zova-social-paid-staging.onrender.com"))
        XCTAssertTrue(PurchaseControlGate.enabled(server: staging, buildSetting: "YES"))
        for setting in [nil, "NO", "true"] as [String?] {
            XCTAssertFalse(PurchaseControlGate.enabled(server: staging, buildSetting: setting))
        }
        for address in ["https://zova-social.com", "http://zova-social-paid-staging.onrender.com", "https://zova-social-paid-staging.onrender.com.example.com"] {
            XCTAssertFalse(PurchaseControlGate.enabled(server: try XCTUnwrap(URL(string: address)), buildSetting: "YES"))
        }
    }

    func testPendingLocksControlButCancellationDoesNotInventSuccess() {
        let pending = IsolatedPurchaseOutcome.inspect(.success(.pending))
        XCTAssertTrue(pending.stopTesting)
        XCTAssertTrue(pending.message.contains("no Zova access"))
        let cancelled = IsolatedPurchaseOutcome.inspect(.success(.userCancelled))
        XCTAssertFalse(cancelled.stopTesting)
        XCTAssertTrue(cancelled.codes.isEmpty)
        XCTAssertTrue(cancelled.message.contains("whether you saw"))
    }

    func testTLSFailurePreservesCodesButNeverPrivateCertificateOrAccountData() {
        let nested = NSError(domain: "NSOSStatusErrorDomain", code: -67880,
            userInfo: [NSLocalizedDescriptionKey: "private-account@example.com"])
        let error = NSError(domain: NSURLErrorDomain, code: -1202,
            userInfo: [NSUnderlyingErrorKey: nested, NSURLErrorFailingURLStringErrorKey: "https://example.com/?secret"])
        let outcome = IsolatedPurchaseOutcome.inspect(.failure(error))
        XCTAssertEqual(outcome.codes, ["NSURLErrorDomain:-1202", "NSOSStatusErrorDomain:-67880"])
        XCTAssertFalse(outcome.stopTesting)
        XCTAssertFalse(outcome.message.contains("private"))
    }

    func testClockComparisonUsesServerDateWithoutInventingMissingDate() {
        let time = ISO8601DateFormatter().date(from: "2026-12-09T20:08:30Z")!
        XCTAssertEqual(PurchaseConnectionCheck.clockDifference(serverDate: "Wed, 09 Dec 2026 20:08:00 GMT", now: time), 30)
        XCTAssertNil(PurchaseConnectionCheck.clockDifference(serverDate: nil, now: time))
        XCTAssertNil(PurchaseConnectionCheck.clockDifference(serverDate: "invalid", now: time))
    }

    func testConnectionProbeUsesNoCredentialsAndDoesNotCallHTTP403APurchaseFailure() async {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [PurchaseProbeTransport.self]
        let report = await PurchaseConnectionCheck.run(configuration: configuration)
        XCTAssertEqual(report.components(separatedBy: "HTTPS response 403").count - 1, 2)
        XCTAssertTrue(report.contains("does not establish purchase availability"))
        XCTAssertFalse(report.contains("private-response-body"))
        XCTAssertNil(configuration.httpCookieStorage)
        XCTAssertNil(configuration.urlCredentialStorage)
        XCTAssertNil(configuration.urlCache)
    }
}

private final class PurchaseProbeTransport: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        XCTAssertEqual(request.httpMethod, "HEAD")
        XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
        XCTAssertNil(request.value(forHTTPHeaderField: "Cookie"))
        XCTAssertTrue(PurchaseConnectionCheck.hosts.contains(request.url!.host!))
        let response = HTTPURLResponse(url: request.url!, statusCode: 403, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data("private-response-body".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() { }
}
