import SwiftUI

enum InboxFilter: String, CaseIterable {
    case all = "All", unread = "Unread", awaiting = "Awaiting reply", care = "Needs care"
    case lead = "Enquiries", resolved = "Resolved"

    func includes(_ row: JSONValue) -> Bool {
        switch self {
        case .all: return true
        case .unread: return row["unread"].bool
        case .awaiting: return !row["resolved"].bool && row["delivery"].string == "ready"
        case .care: return !row["resolved"].bool && row["priority"].string == "Needs care"
        case .lead: return !row["resolved"].bool && row["priority"].string == "Enquiry"
        case .resolved: return row["resolved"].bool
        }
    }
}

struct InboxLauncher: View {
    @EnvironmentObject private var store: ProductStore
    let connect: (String) async -> Void
    @State private var show = false
    @State private var unread = 0

    var body: some View {
        Button { show = true } label: {
            Label("Inbox", systemImage: "tray").font(.subheadline.weight(.semibold))
                .frame(minWidth: 44, minHeight: 44)
                .overlay(alignment: .topTrailing) {
                    if unread > 0 {
                        Text("\(unread)").font(.caption2.bold()).padding(4)
                            .background(ZovaDesign.purple, in: Capsule()).foregroundStyle(.white).offset(x: 8)
                    }
                }
        }
        .disabled(store.busy).accessibilityIdentifier("studio-inbox")
        .accessibilityValue(unread > 0 ? "\(unread) unread at last refresh" : "")
        .sheet(isPresented: $show) {
            NativeInboxView(connect: connect, unread: $unread).environmentObject(store)
        }
    }
}

private func platformTitle(_ value: JSONValue) -> String {
    SocialPlatform(rawValue: value["platform"].string)?.title ?? "Social"
}

private struct NativeInboxView: View {
    @EnvironmentObject private var store: ProductStore
    @Environment(\.dismiss) private var dismiss
    let connect: (String) async -> Void
    @Binding var unread: Int
    @State private var rows: [JSONValue] = []
    @State private var info = JSONValue.null
    @State private var sample = false
    @State private var working = false
    @State private var problem = ""
    @State private var platform = ""
    @State private var filter = InboxFilter.all
    @State private var selected: JSONValue?
    @State private var drafts: [String:String] = [:]
    @State private var discard = false

    private var visible: [JSONValue] {
        rows.filter { (platform.isEmpty || $0["platform"].string == platform) && filter.includes($0) }
    }
    private var hasDrafts: Bool { drafts.values.contains { !$0.isEmpty } }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    if info["samples"].bool {
                        Button(sample ? "Return to connected accounts" : "Try sample comments") {
                            Task { await reload(example: !sample) }
                        }.disabled(working).accessibilityIdentifier("inbox-samples")
                    }
                    if sample {
                        Label("Sample conversations. Replies stay here.", systemImage: "lock.fill")
                            .foregroundStyle(ZovaDesign.purple)
                    }
                    if working { ProgressView("Checking comments…") }
                    if !problem.isEmpty {
                        Text(problem).foregroundStyle(.red)
                        Button("Try again") { Task { await reload(example: sample) } }
                    }
                } header: { Text(store.account["brand"]["name"].string) }
                if !sample && !info.isNull {
                    Section("Connections") {
                        ForEach(info["sources"].array.indices, id: \.self) { i in
                            source(info["sources"].array[i])
                        }
                    }
                }
                if !info.isNull {
                    Section {
                        Picker("Platform", selection: $platform) {
                            Text("Both").tag("")
                            Text("Facebook").tag("facebook")
                            Text("Instagram").tag("instagram")
                        }
                        Picker("Show", selection: $filter) {
                            ForEach(InboxFilter.allCases, id: \.rawValue) { choice in
                                if info["premium"].bool || (choice != .care && choice != .lead) {
                                    Text(choice.rawValue).tag(choice)
                                }
                            }
                        }
                    } footer: {
                        Text(sample ? "Fictional examples for this brand." : "Up to 10 top-level text comments on each of the 5 latest posts per account. Pull down to refresh.")
                    }
                    Section("Comments · \(visible.count)") {
                        if visible.isEmpty {
                            Text(rows.isEmpty ? "No comments loaded. Check your connections above." : "No matches. Try another filter.")
                                .foregroundStyle(.secondary)
                        }
                        ForEach(visible, id: \.["id"].string) { row in
                            Button { selected = row } label: {
                                InboxSummary(row: row, hasDraft: !(drafts[row["id"].string] ?? "").isEmpty)
                            }.disabled(working).buttonStyle(.plain).accessibilityIdentifier("inbox-comment")
                        }
                    }
                }
            }
            .navigationTitle("Inbox")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { if hasDrafts { discard = true } else { dismiss() } }
                }
            }
            .confirmationDialog("Discard unsent replies?", isPresented: $discard, titleVisibility: .visible) {
                Button("Discard drafts", role: .destructive) { dismiss() }
                Button("Keep editing", role: .cancel) {}
            }
            .refreshable { await reload(example: sample) }
            .task { if info.isNull { await reload(example: false) } }
            .sheet(isPresented: Binding(get: { selected != nil }, set: { if !$0 { selected = nil } })) {
                if let row = selected {
                    InboxThread(item: row, premium: info["premium"].bool,
                                draft: Binding(get: { drafts[row["id"].string] ?? "" },
                                               set: { drafts[row["id"].string] = $0 })) { changed in
                        if let i = rows.firstIndex(where: { $0["id"] == changed["id"] }) { rows[i] = changed }
                        if !sample { unread = rows.filter { $0["unread"].bool }.count }
                    }.environmentObject(store)
                }
            }
        }
        .interactiveDismissDisabled(hasDrafts)
        .tint(ZovaDesign.purple)
    }

    @ViewBuilder private func source(_ item: JSONValue) -> some View {
        let key = item["platform"].string
        let status = item["status"].string
        if status != "later" {
            let name = item["name"].string
            VStack(alignment: .leading, spacing: 6) {
                Text(platformTitle(item) + (name.isEmpty ? "" : " · \(name)")).font(.headline)
                if status == "ready" {
                    Label("Comments loaded", systemImage: "checkmark.circle").font(.subheadline)
                } else {
                    Text(guidance(status)).font(.subheadline).foregroundStyle(.secondary)
                    if info["comment_login"].bool && ProductConnections.canConnect(key, account: store.account) {
                        Button("Connect with comment access") {
                            Task {
                                working = true
                                await connect(key)
                                working = false
                                await reload(example: false)
                                if let message = store.error { problem = message }
                            }
                        }.disabled(working || store.busy).frame(minHeight: 44)
                    }
                }
            }
        }
    }

    private func guidance(_ status: String) -> String {
        switch status {
        case "moderator": return "Ask the Page owner for permission to moderate comments."
        case "unavailable": return "Comments couldn’t load. Refresh or check your permissions on Meta."
        case "reconnect": return "Your permission has expired. Reconnect this account."
        default: return info["comment_login"].bool
            ? "Choose “Connect with comment access” in the browser. Meta may limit access to testers."
            : "Comment access isn’t available for this account yet."
        }
    }

    @MainActor private func reload(example: Bool) async {
        guard !working, selected == nil else { return }
        working = true
        defer { working = false }
        do {
            let next = try await store.request(example ? "/api/inbox?sample=true" : "/api/inbox", method: "POST", body: .object([:]))
            guard !Task.isCancelled, !next["items"].isNull else { return }
            if example != sample || !next["premium"].bool && (filter == .lead || filter == .care) {
                filter = .all
                platform = ""
            }
            sample = example
            info = next
            rows = next["items"].array
            if !sample { unread = rows.filter { $0["unread"].bool }.count }
            problem = ""
        } catch {
            if case ZovaFailure.signInRequired = error { store.handle(error) }
            problem = "Couldn’t refresh Inbox. \(error.localizedDescription)"
        }
    }
}

private struct InboxSummary: View {
    let row: JSONValue
    let hasDraft: Bool
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                if row["unread"].bool {
                    Circle().fill(ZovaDesign.purple).frame(width: 10, height: 10).accessibilityLabel("Unread")
                }
                Text(row["author"].string).font(.headline)
                Spacer()
                Image(systemName: "chevron.right").foregroundStyle(.secondary)
            }
            Text(platformTitle(row) + " · " + row["name"].string).font(.caption).foregroundStyle(.secondary)
            Text(row["text"].string).lineLimit(3)
            HStack {
                Text(status).font(.caption.bold()).foregroundStyle(ZovaDesign.purple)
                Spacer()
                Text(Date(timeIntervalSince1970: Double(row["time"].int)), style: .relative)
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.padding(.vertical, 4).contentShape(Rectangle())
    }
    private var status: String {
        switch row["delivery"].string {
        case "unknown": return "Check delivery"
        case "sent": return row["resolved"].bool ? "Resolved" : "Replied"
        case "simulated": return row["resolved"].bool ? "Resolved" : "Simulated"
        default:
            if row["resolved"].bool { return "Resolved" }
            if hasDraft { return "Draft" }
            return row["priority"].string.isEmpty ? "Awaiting reply" : row["priority"].string
        }
    }
}
