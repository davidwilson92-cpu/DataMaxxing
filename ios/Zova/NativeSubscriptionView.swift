import StoreKit
import SwiftUI

struct NativeSubscriptionView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var products: [Product] = []
    @State private var loadError = false

    var body: some View {
        NavigationStack {
            List {
                ForEach(products, id: \.id) { product in
                    NavigationLink(value: product.id) {
                        VStack(alignment: .leading, spacing: 5) {
                            Text(product.displayName).font(.headline)
                            Text(product.displayPrice).foregroundStyle(.secondary)
                        }
                    }.accessibilityIdentifier(product.id)
                }
                if products.isEmpty {
                    if loadError {
                        Text("Plans are currently unavailable.")
                        Button("Try again") { Task { await loadProducts() } }
                    } else { ProgressView("Loading plans") }
                }
            }
            .navigationTitle("Subscriptions")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
            .navigationDestination(for: String.self) { id in
                if let product = products.first(where: { $0.id == id }) {
                    NativePlanDetail(product: product)
                }
            }
        }.task { await loadProducts() }
    }

    private func loadProducts() async {
        loadError = false
        do {
            let available = try await Product.products(for: AppleSubscriptions.productIDs)
            products = AppleSubscriptions.productIDs.compactMap { id in available.first { $0.id == id } }
            loadError = products.isEmpty
        } catch { loadError = true }
    }
}

struct NativePlanDetail: View {
    let product: Product
    var body: some View {
        SubscriptionStoreView(productIDs: [product.id]) {
            VStack(alignment: .leading, spacing: 12) {
                Text(product.displayName).font(.largeTitle.bold())
                Text(product.description).font(.body)
            }.frame(maxWidth: .infinity, alignment: .leading).padding()
        }
        .subscriptionStoreButtonLabel(.multiline)
        .storeButton(.visible, for: .restorePurchases)
        .subscriptionStorePolicyDestination(url: URL(string: "https://zova-social.com/privacy-policy")!, for: .privacyPolicy)
        .subscriptionStorePolicyDestination(url: URL(string: "https://zova-social.com/terms-of-service")!, for: .termsOfService)
    }
}
