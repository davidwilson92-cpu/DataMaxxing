import SwiftUI

struct InboxThread: View {
    @EnvironmentObject private var store: ProductStore
    @Environment(\.dismiss) private var dismiss
    let item: JSONValue
    let premium: Bool
    @Binding var draft: String
    let update: (JSONValue) -> Void
    @State private var changes = JSONValue.null
    @State private var working = false
    @State private var problem = ""
    @State private var suggestion = ""
    @State private var confirm = false
    @State private var consent = false
    @State private var uncertain = false
    @State private var submitted = ""
    @FocusState private var editing: Bool

    private var sample: Bool { item["sample"].bool }
    private var delivery: String { (changes.isNull ? item : changes)["delivery"].string }
    private var resolved: Bool { (changes.isNull ? item : changes)["resolved"].bool }
    private var destination: String {
        let platform = SocialPlatform(rawValue: item["platform"].string)?.title ?? "Social"
        return "\(platform) · \(item["name"].string)"
    }
    private var message: String { draft.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(destination).font(.headline)
                    Text(item["post"].string.isEmpty ? "Post without a caption" : item["post"].string)
                        .foregroundStyle(.secondary)
                } header: { Text(sample ? "Sample post" : "Original post") }
                Section {
                    Text(item["author"].string).font(.headline)
                    Text(item["text"].string).textSelection(.enabled)
                } header: { Text("Comment") }
                if premium && !uncertain && delivery == "ready" && !resolved && !item["reason"].string.isEmpty {
                    Section {
                        Text(item["reason"].string)
                    } header: { Text(item["rank"].int > 0 ? "Why reply" : "Worth considering") }
                }
                if uncertain || delivery == "unknown" {
                    Section {
                        Label("Delivery unconfirmed", systemImage: "exclamationmark.triangle").font(.headline)
                        Text(sample ? "Refresh the sample Inbox to check the result. Nothing was posted." :
                            "Check the original post on \(destination) before doing anything else. Zova won’t send it again.")
                    }
                } else if delivery == "sent" || delivery == "simulated" {
                    Section {
                        Label(sample ? "Reply simulated. Nothing posted." : "Public reply sent", systemImage: "checkmark.circle.fill")
                        if !submitted.isEmpty { Text(submitted) }
                    }
                } else if !resolved && delivery == "ready" {
                    composer
                }
                if working { ProgressView("Please wait…") }
                if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
                if !uncertain && delivery != "unknown" {
                    Button(resolved ? "Reopen conversation" : "Mark resolved") {
                        Task { await act(resolved ? "reopen" : "resolve") }
                    }.disabled(working)
                }
            }
            .navigationTitle(sample ? "Sample reply" : "Public reply")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Inbox") { dismiss() }.disabled(working)
                }
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") { editing = false }
                }
            }
            .task { if item["unread"].bool { await act("read") } }
            .sheet(isPresented: $consent) { NativeAIConsentView().environmentObject(store) }
            .alert(sample ? "Simulate reply?" : "Post publicly as \(destination)?", isPresented: $confirm) {
                Button("Cancel", role: .cancel) {}
                Button(sample ? "Simulate" : "Post reply") { Task { await act("reply") } }
            } message: { Text(message) }
        }
        .interactiveDismissDisabled(working)
        .tint(ZovaDesign.purple)
    }

    @ViewBuilder private var composer: some View {
        if premium {
            Section {
                Menu {
                    ForEach(["Brand voice","Friendlier","Professional","Alternative"], id: \.self) { tone in
                        Button(tone) {
                            if !store.account["ai"]["allowed"].bool && store.account["ai"]["required"].bool {
                                consent = true
                            } else {
                                Task { await act("suggest", tone: tone) }
                            }
                        }
                    }
                } label: { Label("Suggest a reply", systemImage: "sparkles") }
                .disabled(working)
                if !suggestion.isEmpty {
                    Text(suggestion)
                    Button(message.isEmpty ? "Use suggestion" : "Replace draft with suggestion") {
                        draft = suggestion
                        suggestion = ""
                        editing = true
                    }.disabled(working)
                }
            } header: { Text("AI draft") } footer: {
                Text("Shares this comment, post and voice with OpenAI. Uses one AI action. Check details before sending.")
            }
        }
        Section {
            TextField("Write a reply…", text: $draft, axis: .vertical)
                .lineLimit(3...12).focused($editing).disabled(working)
                .accessibilityIdentifier("inbox-reply-text")
            Text("\(message.unicodeScalars.count) / 1,000").font(.caption).foregroundStyle(.secondary)
            Button(sample ? "Review sample reply" : "Review public reply") {
                editing = false
                confirm = true
            }.buttonStyle(ZovaPrimary()).disabled(working || message.isEmpty || message.unicodeScalars.count > 1000)
                .accessibilityIdentifier("inbox-review")
        } header: { Text("Your reply") } footer: {
            Text(sample ? "This simulation never posts to social media." :
                "Visible publicly as \(destination). Keep private details out of your reply.")
        }
    }

    @MainActor private func act(_ action: String, tone: String = "") async {
        guard !working, !uncertain else { return }
        working = true
        problem = ""
        defer { working = false }
        var body = ["ref": item["ref"]]
        let path: String
        switch action {
        case "suggest":
            path = "/api/ai/inbox"
            body["tone"] = .string(tone)
        case "reply":
            guard delivery == "ready", !resolved, !message.isEmpty else { return }
            path = "/api/inbox/reply"
            body["message"] = .string(message)
            body["sample"] = .bool(sample)
            body["confirm_public"] = .bool(!sample)
        default:
            path = "/api/inbox/mark"
            body["action"] = .string(action)
        }
        do {
            let result = try await store.request(path, method: "POST", body: .object(body))
            if action == "suggest" {
                suggestion = result["draft"].string
                if suggestion.isEmpty { problem = "No suggestion available. Try again or write your own." }
                return
            }
            guard !result["delivery"].string.isEmpty else { throw ZovaFailure.invalidResponse }
            changes = result
            var next = item
            for key in ["delivery", "resolved", "unread"] { next[key] = result[key] }
            if action == "reply" && ["sent", "simulated"].contains(result["delivery"].string) {
                submitted = message
                draft = ""
            }
            update(next)
        } catch {
            if case ZovaFailure.signInRequired = error { store.handle(error) }
            if action == "suggest", let issue = error as? ProductError, issue.code == "ai_permission_required" {
                consent = true
                return
            }
            if action == "reply" {
                if let issue = error as? ProductError, (400..<500).contains(issue.status) {
                    problem = issue.message
                } else {
                    uncertain = true
                }
            } else {
                problem = error.localizedDescription
            }
        }
    }
}
