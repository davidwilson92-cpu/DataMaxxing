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
    enum Stage: String {
        case products, purchasePresentation, cancelled, pending
        case currentEntitlements, storeSync, transactionVerification, delivery, finish, accountRefresh
        case appInstallation, appInstallationRefresh, nativeProductView
    }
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
    func purchase(_ product: Product, onStage: (Stage) -> Void = { _ in }, using present: @MainActor (Product, Set<Product.PurchaseOption>) async throws -> Product.PurchaseResult) async throws -> PurchaseOutcome {
        guard Self.productIDs.contains(product.id), product.type == .autoRenewable else {
            throw PurchaseError.unsupportedProduct
        }
        onStage(.purchasePresentation)
        return try await complete(try await present(product, [.appAccountToken(accountToken)]), onStage: onStage)
    }

    // Both the branded button and Apple's ProductView use the same verified,
    // account-bound delivery path. Neither presentation path grants access itself.
    @MainActor
    func complete(_ result: Product.PurchaseResult, onStage: (Stage) -> Void = { _ in }) async throws -> PurchaseOutcome {
        switch result {
        case .success(let result):
            try await reconcile(result, onStage: onStage)
            return .delivered
        case .pending: onStage(.pending); return .pending
        case .userCancelled: onStage(.cancelled); return .cancelled
        @unknown default: throw PurchaseError.unknownOutcome
        }
    }

    @MainActor
    func restore(onStage: (Stage) -> Void = { _ in },
                 sync: () async throws -> Void = { try await AppStore.sync() }) async throws {
        if try await restoreCurrentAccount(onStage: onStage) { return }
        onStage(.storeSync)
        try await sync()
        _ = try await restoreCurrentAccount(onStage: onStage)
    }

    @MainActor
    func restoreCurrentAccount(onStage: (Stage) -> Void = { _ in }) async throws -> Bool {
        onStage(.currentEntitlements)
        var restored = false
        var differentAccount = false
        for await result in Transaction.currentEntitlements {
            guard case .verified(let transaction) = result else { throw PurchaseError.unverified }
            guard Self.productIDs.contains(transaction.productID) else { continue }
            guard transaction.appAccountToken == accountToken else {
                differentAccount = true
                continue
            }
            try await reconcile(result, onStage: onStage)
            restored = true
        }
        if differentAccount && !restored { throw PurchaseError.differentAccount }
        return restored
    }

    @MainActor
    func reconcile(_ result: VerificationResult<Transaction>, onStage: (Stage) -> Void = { _ in }) async throws {
        try Task.checkCancellation()
        onStage(.transactionVerification)
        guard case .verified(let transaction) = result else { throw PurchaseError.unverified }
        guard Self.productIDs.contains(transaction.productID) else { return }
        guard transaction.appAccountToken == accountToken else { throw PurchaseError.differentAccount }
        onStage(.delivery)
        try await deliver(result.jwsRepresentation)
        try Task.checkCancellation()
        onStage(.finish)
        await transaction.finish()
    }
}
