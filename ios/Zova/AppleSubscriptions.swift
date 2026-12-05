import Foundation
import StoreKit

/// The signed-in account supplies its server-issued token. The delivery callback
/// returns only after the server has durably reconciled the signed transaction.
struct AppleSubscriptions {
    static let productIDs = ["basic.monthly", "basic.annual", "premium.monthly", "premium.annual"]
        .map { "com.zovasocial.app." + $0 }

    let accountToken: UUID
    let deliver: (String) async throws -> Void

    enum PurchaseOutcome { case delivered, pending, cancelled }
    enum PurchaseError: Error { case unsupportedProduct, unverified, unknownOutcome }

    func products() async throws -> [Product] {
        let available = try await Product.products(for: Self.productIDs)
        return Self.productIDs.compactMap { id in available.first { $0.id == id && $0.type == .autoRenewable } }
    }

    func purchase(_ product: Product) async throws -> PurchaseOutcome {
        guard Self.productIDs.contains(product.id), product.type == .autoRenewable else {
            throw PurchaseError.unsupportedProduct
        }
        switch try await product.purchase(options: [.appAccountToken(accountToken)]) {
        case .success(let result):
            try await reconcile(result)
            return .delivered
        case .pending: return .pending
        case .userCancelled: return .cancelled
        @unknown default: throw PurchaseError.unknownOutcome
        }
    }

    func restore() async throws {
        try await AppStore.sync()
        for await result in Transaction.currentEntitlements {
            try await reconcile(result)
        }
    }

    func reconcile(_ result: VerificationResult<Transaction>) async throws {
        guard case .verified(let transaction) = result else { throw PurchaseError.unverified }
        guard Self.productIDs.contains(transaction.productID) else { return }
        guard transaction.appAccountToken == accountToken else { throw PurchaseError.unsupportedProduct }
        try await deliver(result.jwsRepresentation)
        await transaction.finish()
    }
}
