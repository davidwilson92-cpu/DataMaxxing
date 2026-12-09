import Foundation

private final class PurchaseProbeRedirectGuard: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

enum PurchaseConnectionCheck {
    static let hosts = ["sandbox.itunes.apple.com", "amp-api.sandbox.apple.com"]

    /// Explicit, credential-free HTTPS probes. Default system TLS validation stays
    /// enabled. A response (including 403/404) is connectivity evidence only; this
    /// is not StoreKit's authenticated request or its private pinning policy.
    static func run(configuration: URLSessionConfiguration = .ephemeral) async -> String {
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        configuration.timeoutIntervalForRequest = 10
        configuration.timeoutIntervalForResource = 15
        let session = URLSession(configuration: configuration, delegate: PurchaseProbeRedirectGuard(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        var results = ["Apple HTTPS checks (not a purchase or account test)"]
        for host in hosts {
            var request = URLRequest(url: URL(string: "https://\(host)/")!)
            request.httpMethod = "HEAD"
            request.cachePolicy = .reloadIgnoringLocalCacheData
            do {
                let (_, response) = try await session.data(for: request)
                if let http = response as? HTTPURLResponse {
                    results.append("\(host): HTTPS response \(http.statusCode). This does not establish purchase availability.")
                    if let offset = clockDifference(serverDate: http.value(forHTTPHeaderField: "Date"), now: Date()) {
                        results.append("Device clock minus server Date: approximately \(offset) seconds (response timing/caching can affect this).")
                    }
                } else {
                    results.append("\(host): no HTTP response.")
                }
            } catch {
                results.append("\(host): " + PurchaseSupportDetails.errorCodes(error).joined(separator: " -> "))
            }
        }
        results.append("A successful HTTPS check does not rule out StoreKit-specific trust, account or installation failures.")
        return results.joined(separator: "\n")
    }

    static func clockDifference(serverDate: String?, now: Date) -> Int? {
        guard let serverDate else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
        guard let date = formatter.date(from: serverDate) else { return nil }
        return Int(now.timeIntervalSince(date).rounded())
    }
}
