import SwiftUI

/// Serialise edits from this screen. The server revision also protects other devices.
@MainActor
final class CampaignBriefWriter: ObservableObject {
    private(set) var revision = 0
    private var pending: JSONValue = .null
    private var saved: JSONValue = .null
    private var debounce: Task<Void, Never>?

    func cancelPending() {
        debounce?.cancel()
        debounce = nil
    }

    func queue(_ value: JSONValue, store: ProductStore) {
        debounce?.cancel()
        let authority = store.authority
        debounce = Task { @MainActor in
            do { try await Task.sleep(for: .milliseconds(550)) } catch { return }
            guard authority == store.authority, !Task.isCancelled else { return }
            debounce = nil
            try? await save(value, store: store)
        }
    }

    private var writing: Task<Void, Error>?
    @Published private(set) var note = ""

    func restore(_ value: JSONValue, revision: Int, restored: Bool) {
        debounce?.cancel(); debounce = nil
        self.revision = revision
        saved = value; pending = value
        note = restored ? "Brief restored" : ""
    }

    func save(_ value: JSONValue, store: ProductStore) async throws {
        debounce?.cancel(); debounce = nil
        pending = value
        if let writing { try await writing.value; return }
        guard pending != saved else { return }
        let authority = store.authority
        let task = Task { @MainActor in
            defer { writing = nil }
            do {
                while pending != saved {
                    guard authority == store.authority else { throw CancellationError() }
                    let snapshot = pending
                    var body = snapshot; body["revision"] = .integer(revision)
                    note = "Saving brief…"
                    let reply = try await store.request("/api/campaign-brief", method: "POST", body: body)
                    guard authority == store.authority, reply["revision"].int == revision + 1 else {
                        throw ZovaFailure.server("Reopen the campaign to check your latest brief.")
                    }
                    revision = reply["revision"].int; saved = snapshot
                }
                note = "Brief saved"
            } catch {
                note = "Brief not saved. " + error.localizedDescription
                throw error
            }
        }
        writing = task
        try await task.value
    }
}
