import SwiftUI

/// Each shortcut starts with editable, generic wording. No post, token, customer
/// message, social handle or receipt is copied from the screen that opened it.
struct NativeHelpButton: View {
    @EnvironmentObject private var store: ProductStore
    let title: String
    var category = "Product"
    var prompt = ""
    @State private var showing = false

    var body: some View {
        Button { showing = true } label: {
            Label(title, systemImage: "questionmark.bubble")
                .multilineTextAlignment(.leading).frame(minHeight: 44)
        }
        .buttonStyle(.borderless)
        .sheet(isPresented: $showing) {
            NativeSupportView(store: store, category: category, question: prompt)
        }
    }
}

/// Can be used before a session exists, including during verification and recovery.
struct NativeSupportEmail: View {
    var reference = ""
    private var url: URL {
        var parts = URLComponents()
        parts.scheme = "mailto"
        parts.path = "support@zova-social.com"
        if !reference.isEmpty {
            parts.queryItems = [URLQueryItem(name: "subject", value: "Follow up " + reference)]
        }
        return parts.url ?? URL(string: "mailto:support@zova-social.com")!
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Link(destination: url) {
                Label(reference.isEmpty ? "Email support directly" : "Follow up by email", systemImage: "envelope")
                    .frame(minHeight: 44)
            }.accessibilityHint(reference)
            Text(verbatim: "support@zova-social.com").font(.callout).textSelection(.enabled)
            if reference.isEmpty {
                Text("Never send passwords, verification codes, reset links or payment details.").font(.footnote)
            }
        }
    }
}

struct NativeSupportView: View {
    @ObservedObject var store: ProductStore
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme
    @State private var category: String
    @State private var question: String
    @State private var answer = ""
    @State private var topic = ""
    @State private var previousTopic = ""
    @State private var handoff = false
    @State private var review = false
    @State private var contactOnly = false
    @State private var history = false
    @State private var reference = ""
    @State private var notice = ""
    @State private var notified = false
    @State private var issue = ""
    @State private var sending = false
    @State private var checking = false
    @State private var lookup: Task<Void, Never>?
    @State private var rating = ""
    @State private var requestID = UUID()
    @FocusState private var typing: Bool
    @AccessibilityFocusState private var resultFocus: Bool

    init(store: ProductStore, category: String = "Product", question: String = "") {
        self.store = store
        _category = State(initialValue: category)
        _question = State(initialValue: question)
    }

    private var text: String { question.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var valid: Bool { (4...1200).contains(text.unicodeScalars.count) }
    private var email: String { store.account["profile"]["email"].string }
    private var owner: Int { store.account["profile"]["id"].int }
    private var allowAI: Bool { store.account["ai"]["allowed"].bool }
    private var accent: Color { scheme == .dark ? ZovaDesign.violet : ZovaDesign.purple }
    private var panel: Color { scheme == .dark ? ZovaDesign.ink : ZovaDesign.pale }
    private var version: String {
        let info = Bundle.main.infoDictionary
        let name = info?["CFBundleShortVersionString"] as? String ?? "0"
        let build = info?["CFBundleVersion"] as? String ?? "0"
        return "\(name) (\(build))"
    }
    private var systemVersion: String {
        let os = ProcessInfo.processInfo.operatingSystemVersion
        return "\(os.majorVersion).\(os.minorVersion).\(os.patchVersion)"
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if !reference.isEmpty {
                            receipt
                        } else if review {
                            confirmation
                        } else {
                            compose
                        }
                        if !issue.isEmpty {
                            Label(issue, systemImage: "exclamationmark.circle")
                                .font(.callout).accessibilityFocused($resultFocus).id("issue")
                        }
                        if reference.isEmpty && !review {
                            Divider()
                            NativeSupportEmail()
                        }
                    }.padding(20).frame(maxWidth: 580, alignment: .leading)
                }
                .scrollDismissesKeyboard(.interactively)
                .onChange(of: answer) { _, value in
                    if !value.isEmpty { proxy.scrollTo("answer", anchor: .top); resultFocus = true }
                }
                .onChange(of: issue) { _, value in
                    if !value.isEmpty { proxy.scrollTo("issue", anchor: .bottom); resultFocus = true }
                }
                .onChange(of: review) { _, value in
                    proxy.scrollTo(value ? "confirm" : "start", anchor: .top)
                }
                .onChange(of: reference) { _, value in
                    if !value.isEmpty { proxy.scrollTo("receipt", anchor: .top); resultFocus = true }
                }
            }
            .navigationTitle("Help & support")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") { dismiss() }.accessibilityLabel("Close Help & support")
                }
                ToolbarItem(placement: .primaryAction) {
                    Button("My requests") { typing = false; history = true }
                        .accessibilityIdentifier("support-history")
                }
            }
        }
        .buttonStyle(.automatic).foregroundStyle(.primary).tint(accent)
        .disabled(sending).interactiveDismissDisabled(sending)
        .sheet(isPresented: $history) { SupportHistory(store: store) }
        .onDisappear { lookup?.cancel(); checking = false }
        .onChange(of: store.authority) { _, _ in dismiss() }
    }

    private var receipt: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label(notified ? "Sent to Zova support" : "Request saved",
                  systemImage: notified ? "checkmark.circle.fill" : "tray.full")
                .font(.title2.bold()).accessibilityAddTraits(.isHeader).accessibilityFocused($resultFocus)
            Text("Reference \(reference)").font(.headline).textSelection(.enabled)
            if !notice.isEmpty { Text(verbatim: notice) }
            if notified {
                Text("Look for a reply at \(email).")
            } else if notice.isEmpty {
                Text("The email notification is unconfirmed. Your request is in My requests.")
            }
            Text("Include this reference if you need to follow up.").font(.callout)
            NativeSupportEmail(reference: reference)
            Button("Done") { dismiss() }.buttonStyle(ZovaPrimary())
        }.id("receipt")
    }

    private var confirmation: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Send to a person").font(.title2.bold()).accessibilityAddTraits(.isHeader)
            Text(category).font(.headline)
            Text(verbatim: text).fixedSize(horizontal: false, vertical: true).textSelection(.enabled).privacySensitive()
            Button("Edit message") { issue = ""; review = false }.frame(minHeight: 44)
            Divider()
            Text("Reply to").font(.headline)
            Text(verbatim: email).privacySensitive()
            Text("Zova support receives your message, account email, plan and billing provider, app version \(version), iOS version \(systemVersion) and the last guide topic if available. No posts or receipts are attached.")
            Text("Messages are encrypted in Zova for up to 30 days. Email copies are kept separately.").font(.footnote)
            Button(sending ? "Sending…" : "Send to support") {
                guard !sending else { return }
                sending = true
                Task { await send() }
            }.buttonStyle(ZovaPrimary()).accessibilityIdentifier("support-send")
            if !issue.isEmpty { NativeSupportEmail() }
        }.id("confirm")
    }

    private var compose: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(contactOnly ? "Contact a person" : "How can we help?").font(.title.bold())
                .accessibilityAddTraits(.isHeader).id("start")
            Picker("Topic", selection: $category) {
                ForEach(["Product", "Billing", "Connections", "Account", "Other"], id: \.self) { Text($0) }
            }.pickerStyle(.menu).frame(minHeight: 44).disabled(checking)
            TextField("Describe what you need help with", text: $question, axis: .vertical)
                .focused($typing).lineLimit(3...8).padding(14)
                .background(panel, in: RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(accent, lineWidth: typing ? 2 : 1))
                .privacySensitive().disabled(checking).accessibilityIdentifier("support-question")
            if text.unicodeScalars.count > 1200 {
                Text("Please shorten your message to 1,200 characters.").font(.callout)
            } else if !text.isEmpty && !valid {
                Text("Please enter at least four characters.").font(.callout)
            } else {
                Text("Leave out passwords, codes, reset links and payment details.").font(.footnote)
            }
            if contactOnly {
                Text("Describe the issue and what you’ve tried. You can review your message before sending.").font(.callout)
                Button("Back to the guide") { contactOnly = false }.frame(minHeight: 44)
            } else if !answer.isEmpty {
                response
            } else {
                if !previousTopic.isEmpty {
                    Button("Clear previous guide topic") { previousTopic = "" }.frame(minHeight: 44).disabled(checking)
                }
                Text(allowAI ? "Ask Zova may share your question with OpenAI to find a guide answer. Contact a person to skip AI." : "AI sharing is off. You can search the guide or contact a person.").font(.footnote)
                Button(checking ? "Checking…" : (allowAI ? "Ask Zova" : "Search guide")) {
                    guard !checking && valid else { return }
                    typing = false
                    checking = true
                    lookup = Task { await ask() }
                }.buttonStyle(ZovaPrimary()).disabled(!valid || checking).accessibilityIdentifier("support-ask")
            }
            Button {
                guard valid else { contactOnly = true; typing = true; return }
                typing = false
                lookup?.cancel()
                checking = false
                review = true
                issue = ""
            } label: {
                Label(contactOnly ? "Review message" : "Contact a person", systemImage: "envelope").font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .overlay(RoundedRectangle(cornerRadius: 13).stroke(accent))
            }.accessibilityIdentifier("support-review")
            if !contactOnly && text.isEmpty && previousTopic.isEmpty { suggestions }
        }
        .onChange(of: question) { _, _ in changed() }
        .onChange(of: category) { _, _ in previousTopic = ""; changed() }
    }

    private var suggestions: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Common questions").font(.headline).accessibilityAddTraits(.isHeader)
            suggestion("Which plan includes Campaigns?", "Product").accessibilityIdentifier("support-example")
            suggestion("How do I restore a purchase?", "Billing")
            suggestion("How do I cancel my subscription?", "Billing")
            suggestion("How do I connect Instagram?", "Connections")
            suggestion("Where are my saved posts?", "Product")
        }
    }

    private func suggestion(_ title: String, _ type: String) -> some View {
        Button { category = type; question = title; typing = false } label: {
            Text(title).multilineTextAlignment(.leading).frame(minHeight: 44)
        }
    }

    private var response: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(handoff ? "A person can help" : "Zova guide", systemImage: handoff ? "person.crop.circle" : "book")
                .font(.headline).accessibilityAddTraits(.isHeader)
            Text(verbatim: answer).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("support-answer").accessibilityFocused($resultFocus)
            if answer.contains("reportaproblem.apple.com") {
                Link("Request a refund from Apple", destination: URL(string: "https://reportaproblem.apple.com/")!)
                    .frame(minHeight: 44)
            }
            if !handoff && !topic.isEmpty {
                ratingView
                Button("Ask a follow-up") {
                    previousTopic = topic
                    question = ""
                    typing = true
                }.frame(minHeight: 44)
            }
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(panel, in: RoundedRectangle(cornerRadius: 16)).id("answer")
    }

    @ViewBuilder private var ratingView: some View {
        if rating.isEmpty {
            Text("Did this answer help?").font(.subheadline.bold())
            NativeAdaptiveRow(spacing: 20) {
                Button("Yes") { rate(true) }.frame(minWidth: 44, minHeight: 44)
                    .accessibilityLabel("Helpful answer")
                Button("No") { rate(false) }.frame(minWidth: 44, minHeight: 44)
                    .accessibilityLabel("Unhelpful answer")
            }
        } else {
            Text(rating).font(.callout).accessibilityAddTraits(.updatesFrequently)
        }
    }

    private func rate(_ helpful: Bool) {
        guard rating.isEmpty else { return }
        let id = requestID
        var data: [String: JSONValue] = ["topic": .string(topic), "helpful": .bool(helpful)]
        if owner > 0 { data["account_id"] = .integer(owner) }
        rating = "Saving feedback…"
        Task {
            do {
                _ = try await store.request("/api/support/feedback", method: "POST", body: .object(data))
                guard id == requestID else { return }
                rating = helpful ? "Thanks for your feedback." : "Thanks. You can contact a person below without repeating your question."
            } catch {
                guard id == requestID else { return }
                rating = "Feedback couldn’t be saved. You can still contact a person."
            }
        }
    }

    private func changed() {
        requestID = UUID()
        rating = ""
        issue = ""
        answer = ""
        topic = ""
        handoff = false
    }

    private func payload() -> [String: JSONValue] {
        var values: [String: JSONValue] = ["question": .string(text), "category": .string(category)]
        if owner > 0 { values["account_id"] = .integer(owner) }
        return values
    }

    private func ask() async {
        defer { if !Task.isCancelled { checking = false } }
        issue = ""
        do {
            var values = payload()
            values["use_ai"] = .bool(allowAI)
            if !previousTopic.isEmpty { values["previous_topic"] = .string(previousTopic) }
            let result = try await store.request("/api/support/ask", method: "POST", body: .object(values))
            guard !Task.isCancelled else { return }
            guard !result["answer"].string.isEmpty else { throw ZovaFailure.invalidResponse }
            handoff = result["handoff"].bool
            topic = result["topic"].string
            answer = result["answer"].string
        } catch {
            if Task.isCancelled || error is CancellationError { return }
            if case ZovaFailure.signInRequired = error {
                issue = "Your sign-in expired. Sign in again or email support directly."
            } else if let e = error as? ProductError, [400, 409, 422, 429].contains(e.status) {
                issue = e.message
            } else {
                handoff = true
                answer = "We couldn’t check the guide. Contact a person below or email support directly."
            }
        }
    }

    private func send() async {
        defer { sending = false }
        issue = ""
        do {
            var values = payload()
            values["request_id"] = .string(requestID.uuidString)
            values["confirmed"] = .bool(true)
            values["ticket_version"] = .integer(1)
            values["app_version"] = .string(version)
            values["os_version"] = .string(systemVersion)
            let context = (topic.isEmpty || topic == "human") ? previousTopic : topic
            if !context.isEmpty { values["previous_topic"] = .string(context) }
            let result = try await store.request("/api/support/requests", method: "POST", body: .object(values))
            guard !result["reference"].string.isEmpty,
                  result["sent"].bool || !result["status"].string.isEmpty else { throw ZovaFailure.invalidResponse }
            notified = result["sent"].bool
            notice = result["notice"].string
            reference = result["reference"].string
        } catch {
            if error is CancellationError { return }
            if case ZovaFailure.signInRequired = error {
                issue = "Your sign-in expired. Copy your message before signing in again, or email support directly."
            } else if let e = error as? ProductError, [400, 409, 422, 429, 503].contains(e.status) {
                issue = e.message
            } else {
                issue = "We couldn’t confirm receipt. Check My requests before sending again, or email support directly."
            }
        }
    }
}

private struct SupportHistory: View {
    @ObservedObject var store: ProductStore
    @Environment(\.dismiss) private var dismiss
    @State private var rows: [JSONValue] = []
    @State private var loading = true
    @State private var issue = ""
    @State private var edit: JSONValue = .null
    @State private var saving = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    if loading {
                        ProgressView("Checking requests…")
                    } else if !issue.isEmpty {
                        Label(issue, systemImage: "exclamationmark.circle")
                        Button("Refresh") { Task { await reload() } }.frame(minHeight: 44)
                        NativeSupportEmail()
                    } else if rows.isEmpty {
                        Text("No recent requests").font(.title2.bold()).accessibilityAddTraits(.isHeader)
                        Text("Requests sent through Help & support appear here. Direct emails stay in your email app.")
                    } else {
                        Text("Recent requests").font(.headline).accessibilityAddTraits(.isHeader)
                        Text("Updates and replies come by email. Include your reference to follow up.").font(.callout)
                        ForEach(rows, id: \.["reference"].string) { row in
                            requestCard(row)
                        }
                    }
                }.padding(20).frame(maxWidth: 580, alignment: .leading)
            }
            .refreshable { if !loading && !saving { await reload() } }
            .navigationTitle("My requests").navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() } }
        }
        .task { await reload() }
        .disabled(saving).interactiveDismissDisabled(saving)
        .onChange(of: store.authority) { _, _ in dismiss() }
        .confirmationDialog("Update this request?", isPresented: Binding(
            get: { !edit.isNull }, set: { if !$0 { edit = .null } }
        ), titleVisibility: .visible, presenting: edit) { selected in
            Button(selected["status"].string == "Resolved" ? "Reopen request" : "Mark as resolved") {
                Task { await update(selected) }
            }
        } message: { selected in
            Text("This changes the status of \(selected["reference"].string). No email will be sent.")
        }
    }

    private func requestCard(_ row: JSONValue) -> some View {
        let ref = row["reference"].string
        let status = row["status"].string
        return VStack(alignment: .leading, spacing: 10) {
            Text(row["category"].string + " · " + status).font(.headline).accessibilityAddTraits(.isHeader)
            Text("Reference \(ref)").font(.callout).textSelection(.enabled)
            if let date = Self.date(row["updated"].string) {
                Text("Updated \(date.formatted(date: .abbreviated, time: .shortened))").font(.footnote)
            }
            if !row["notice"].string.isEmpty { Text(verbatim: row["notice"].string).font(.callout) }
            NativeSupportEmail(reference: ref)
            Button(status == "Resolved" ? "Reopen request" : "Mark as resolved") { edit = row }
                .frame(minHeight: 44).disabled(loading || saving)
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 16))
    }

    private static func date(_ string: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        if let value = formatter.date(from: string) { return value }
        formatter.formatOptions.insert(.withFractionalSeconds)
        return formatter.date(from: string)
    }

    private func reload() async {
        loading = true
        defer { loading = false }
        issue = ""
        do {
            let result = try await store.request("/api/support/requests")
            guard case let .array(items) = result["requests"] else { throw ZovaFailure.invalidResponse }
            rows = items
        } catch {
            issue = "We couldn’t check your requests. Refresh or email support directly."
        }
    }

    private func update(_ row: JSONValue) async {
        let ref = row["reference"].string
        let owner = store.account["profile"]["id"].int
        guard !saving, owner > 0, ref.range(of: #"^ZV-[a-zA-Z0-9-]+$"#, options: .regularExpression) != nil else {
            issue = "We couldn’t update this request. Refresh or email support directly."
            return
        }
        saving = true
        defer { saving = false }
        let status = row["status"].string == "Resolved" ? "Open" : "Resolved"
        do {
            _ = try await store.request("/api/support/requests/\(ref)/status", method: "POST", body: .object([
                "account_id": .integer(owner), "status": .string(status)
            ]))
            await reload()
        } catch {
            issue = "Update unconfirmed. Refresh to see the latest status before trying again."
        }
    }
}
