import Foundation
import StoreKit

/// An on-device, opt-in support report. Never include error descriptions or arbitrary
/// userInfo: they can contain account identifiers, URLs, receipts or credentials.
struct PurchaseSupportDetails {
    static func errorCodes(_ error: Error) -> [String] {
        var codes: [String] = []
        var seen = Set<ObjectIdentifier>()
        func visit(_ error: Error, depth: Int) {
            guard depth < 8 else { return }
            if let storeError = error as? StoreKitError {
                switch storeError {
                case .systemError(let underlying):
                    codes.append("StoreKitError.systemError")
                    visit(underlying, depth: depth + 1)
                    return
                case .networkError(let underlying):
                    codes.append("StoreKitError.networkError")
                    visit(underlying, depth: depth + 1)
                    return
                default: break
                }
            }
            let issue = error as NSError
            guard seen.insert(ObjectIdentifier(issue)).inserted else { return }
            let allowedDomains: Set<String> = ["SKErrorDomain", "SKInternalErrorDomain",
                "ASDErrorDomain", "ASDServerErrorDomain", "AMSErrorDomain",
                "AMSServerErrorDomain", "NSURLErrorDomain", "NSCocoaErrorDomain",
                "StoreKit.StoreKitError", "NSOSStatusErrorDomain", "kCFErrorDomainCFNetwork",
                "kCFErrorDomainOSStatus"]
            let domain = allowedDomains.contains(issue.domain) ? issue.domain : "OtherError"
            codes.append("\(domain):\(issue.code)")
            if let underlying = issue.userInfo[NSUnderlyingErrorKey] as? Error {
                visit(underlying, depth: depth + 1)
            }
        }
        visit(error, depth: 0)
        return codes
    }

    static func report(stage: AppleSubscriptions.Stage, error: Error?, productID: String?,
                       currency: String?, storefront: String?, canMakePayments: Bool,
                       version: String, build: String, os: String,
                       presentation: String? = nil, recordedCodes: [String]? = nil) -> String {
        let values = recordedCodes ?? error.map(errorCodes) ?? []
        let codes = values.isEmpty ? "none returned" : values.joined(separator: " -> ")
        return """
        Zova purchase support
        App: \(version) (\(build))
        OS: \(os)
        Time: \(ISO8601DateFormatter().string(from: Date()))
        Step: \(stage.rawValue)
        Purchases allowed: \(canMakePayments)
        Storefront: \(storefront ?? "unavailable")
        Product: \(productID ?? "none selected")
        Currency: \(currency ?? "not applicable")
        Errors: \(codes)
        """ + (presentation.map { "\nPresentation: \($0)" } ?? "")
    }
}
