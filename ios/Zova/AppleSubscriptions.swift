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
    enum PurchaseError: LocalizedError {
        case unsupportedProduct, differentAccount, unverified, unknownOutcome
        var errorDescription: String? {
            switch self {
            case .unsupportedProduct: return "This plan is unavailable. Refresh plans and try again."
            case .differentAccount: return "This purchase belongs to another Zova account. Sign in to the account used for the original purchase."
            case .unverified: return "Apple could not verify this transaction. Use Restore purchases to check again."
            case .unknownOutcome: return "Apple hasn't confirmed the purchase. Use Restore purchases to check for access."
            }
        }
    }

    func products() async throws -> [Product] {
        let available = try await Product.products(for: Self.productIDs)
        return Self.productIDs.compactMap { id in available.first { $0.id == id && $0.type == .autoRenewable } }
    }

    // The caller supplies the purchase action from the visible SwiftUI view so
    // StoreKit receives that scene's presentation context.
    @MainActor
    func purchase(_ product: Product, using present: @MainActor (Product, Set<Product.PurchaseOption>) async throws -> Product.PurchaseResult) async throws -> PurchaseOutcome {
        guard Self.productIDs.contains(product.id), product.type == .autoRenewable else {
            throw PurchaseError.unsupportedProduct
        }
        switch try await present(product, [.appAccountToken(accountToken)]) {
        case .success(let result):
            try await reconcile(result)
            return .delivered
        case .pending: return .pending
        case .userCancelled: return .cancelled
        @unknown default: throw PurchaseError.unknownOutcome
        }
    }

    func restore() async throws {
        if try await restoreCurrentAccount() { return }
        try await AppStore.sync()
        _ = try await restoreCurrentAccount()
    }

    func restoreCurrentAccount() async throws -> Bool {
        var restored = false
        var differentAccount = false
        for await result in Transaction.currentEntitlements {
            guard case .verified(let transaction) = result else { throw PurchaseError.unverified }
            guard Self.productIDs.contains(transaction.productID) else { continue }
            guard transaction.appAccountToken == accountToken else {
                differentAccount = true
                continue
            }
            try await reconcile(result)
            restored = true
        }
        if differentAccount && !restored { throw PurchaseError.differentAccount }
        return restored
    }

    func reconcile(_ result: VerificationResult<Transaction>) async throws {
        guard case .verified(let transaction) = result else { throw PurchaseError.unverified }
        guard Self.productIDs.contains(transaction.productID) else { return }
        guard transaction.appAccountToken == accountToken else { throw PurchaseError.differentAccount }
        try await deliver(result.jwsRepresentation)
        await transaction.finish()
    }
}
