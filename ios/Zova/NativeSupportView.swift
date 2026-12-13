import SwiftUI

/// Support works from the plan screen too. No draft, receipt or social data is attached.
struct NativeSupportView: View {
    @ObservedObject var store: ProductStore
    @Environment(\.dismiss) private var dismiss
    @State private var category = "Product"
    @State private var question = ""
    @State private var answer = ""
    @State private var handoff = false
    @State private var review = false
    @State private var reference = ""
    @State private var issue = ""
    @State private var sending = false
    @State private var checking = false
    @State private var requestID = UUID()
    @FocusState private var typing: Bool

    private var text: String { question.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var valid: Bool { (4...1200).contains(text.unicodeScalars.count) }
    private var email: String { store.account["profile"]["email"].string }
    private var allowAI: Bool { store.account["ai"]["allowed"].bool }

    var body: some View {
        VStack(spacing: 0) {
            NativeSheetHeader(title: "Help & support").padding(.horizontal, 20).disabled(sending)
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    if !reference.isEmpty {
                        ZovaCard {
                            Label("Sent to Zova support", systemImage: "checkmark.circle.fill").font(.headline)
                            Text("Reference \(reference)").textSelection(.enabled)
                            Text("Look for a reply at \(email).")
                            Button("Done") { dismiss() }.buttonStyle(ZovaPrimary())
                        }.accessibilityElement(children: .contain)
                    } else if review {
                        ZovaCard {
                            Text("Send to a person").font(.title2.bold())
                            Text(category).font(.headline)
                            Text(verbatim: text)
                            Text("Zova support will receive this message and your account email (\(email)) so we can reply. No posts or receipts are attached.").font(.callout)
                            Button(sending ? "Sending…" : "Send to support") {
                                guard !sending else { return }
                                sending = true
                                Task { await send() }
                            }.buttonStyle(ZovaPrimary()).accessibilityIdentifier("support-send")
                            Button("Edit message") { issue = ""; review = false }.frame(minHeight: 44)
                        }.disabled(sending)
                    } else {
                        compose
                    }
                    if !issue.isEmpty {
                        Label(issue, systemImage: "exclamationmark.circle").font(.callout)
                            .accessibilityAddTraits(.updatesFrequently)
                    }
                    if reference.isEmpty {
                        Link("Email support directly", destination: URL(string: "mailto:support@zova-social.com")!)
                            .frame(minHeight: 44)
                    }
                }.padding(20)
            }.scrollDismissesKeyboard(.interactively)
        }
        .disabled(sending).interactiveDismissDisabled(sending)
        .background(Color.white).foregroundStyle(ZovaDesign.ink).tint(ZovaDesign.purple)
        .preferredColorScheme(.light)
        .onChange(of: store.authority) { _, _ in dismiss() }
    }

    private var compose: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("How can we help?").font(.title.bold())
            Picker("Topic", selection: $category) {
                ForEach(["Product", "Billing", "Connections", "Account", "Other"], id: \.self) { Text($0) }
            }.pickerStyle(.menu).labelsHidden().accessibilityLabel("Topic")
            TextField("Describe what you need help with", text: $question, axis: .vertical)
                .focused($typing).lineLimit(3...8).padding(14)
                .background(ZovaDesign.pale, in: RoundedRectangle(cornerRadius: 14))
                .accessibilityIdentifier("support-question")
            Text("Leave out passwords, codes and payment details.").font(.footnote)
            if text.unicodeScalars.count > 1200 { Text("Please shorten your message to 1,200 characters.").foregroundStyle(.red) }
            if text.isEmpty {
                Button("Which plan includes Campaigns?") { question = "Which plan includes Campaigns?" }
                    .frame(minHeight: 44).accessibilityIdentifier("support-example")
                Button("How do I restore a purchase?") { category = "Billing"; question = "How do I restore a purchase?" }
                    .frame(minHeight: 44)
            }
            if !answer.isEmpty {
                ZovaCard {
                    Label(handoff ? "A person can help" : "Zova guide", systemImage: handoff ? "person.crop.circle" : "book")
                        .font(.headline)
                    Text(verbatim: answer).accessibilityIdentifier("support-answer")
                }
            } else {
                Text(allowAI ? "Ask Zova can share your question with OpenAI to find a guide answer. To skip AI, contact a person below." : "AI sharing is off. Search the guide or contact a person.").font(.footnote)
                Button(checking ? "Checking…" : (allowAI ? "Ask Zova" : "Search guide")) {
                    guard !checking && valid else { return }
                    typing = false
                    checking = true
                    Task { await ask() }
                }.buttonStyle(ZovaPrimary()).disabled(!valid).accessibilityIdentifier("support-ask")
            }
            Button {
                typing = false
                review = true
                issue = ""
            } label: {
                Label("Contact a person", systemImage: "envelope").font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .overlay(RoundedRectangle(cornerRadius: 13).stroke(ZovaDesign.purple))
            }.disabled(!valid).accessibilityIdentifier("support-review")
        }
        .disabled(checking)
        .onChange(of: question) { _, _ in changed() }
        .onChange(of: category) { _, _ in changed() }
    }

    private func changed() {
        requestID = UUID()
        issue = ""
        answer = ""
        handoff = false
    }

    private func ask() async {
        defer { checking = false }
        issue = ""
        do {
            let result = try await store.request("/api/support/ask", method: "POST", body: .object([
                "question": .string(text), "category": .string(category), "use_ai": .bool(allowAI)
            ]))
            guard !result["answer"].string.isEmpty else { throw ZovaFailure.invalidResponse }
            handoff = result["handoff"].bool
            answer = result["answer"].string
        } catch {
            if error is CancellationError { return }
            handoff = true
            answer = "We couldn’t check the guide. Contact a person below or email support directly."
        }
    }

    private func send() async {
        defer { sending = false }
        issue = ""
        do {
            let result = try await store.request("/api/support/requests", method: "POST", body: .object([
                "question": .string(text), "category": .string(category),
                "request_id": .string(requestID.uuidString), "confirmed": .bool(true)
            ]))
            guard result["sent"].bool, !result["reference"].string.isEmpty else { throw ZovaFailure.invalidResponse }
            reference = result["reference"].string
        } catch {
            if error is CancellationError { return }
            if let e = error as? ProductError, [400, 409, 429, 503].contains(e.status) {
                issue = e.message
            } else {
                issue = "Sending could not be confirmed. Keep this message and try again, or email support directly."
            }
        }
    }
}
