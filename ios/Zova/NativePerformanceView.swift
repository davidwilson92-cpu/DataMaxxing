import SwiftUI

struct NativePerformanceView: View {
    @EnvironmentObject var store: ProductStore
    @Environment(\.dynamicTypeSize) private var textSize
    private struct Selection: Identifiable { let id: Int }
    @State private var selection: Selection?
    @State private var campaigns = false
    @State private var days = 7
    @State private var dashboard: JSONValue = .null
    @State private var question = ""
    @State private var answer = ""
    @State private var loading = false
    @State private var readTask: Task<Void, Never>?
    @State private var readRevision = 0
    private let metrics = [("Views / impressions", "impressions"), ("Engagements", "engagements"), ("Likes", "likes"), ("Comments", "comments"), ("Shares", "shares"), ("Current followers", "followers"), ("Posts", "posts")]
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                NativeAdaptiveRow { Text("Performance").font(.title2.bold()); Spacer(); Button { load(refresh: true) } label: { Image(systemName: "arrow.clockwise").frame(width: 44, height: 44) }.accessibilityLabel("Refresh performance") }
                if !dashboard["campaigns"].isNull {
                    Picker("Performance view", selection: $campaigns) { Text("Posts").tag(false); Text("Campaigns").tag(true) }.pickerStyle(.segmented)
                }
                Picker("Posts published in", selection: $days) { Text("Last 7 days").tag(7); Text("Last 30 days").tag(30) }.pickerStyle(.segmented).onChange(of: days) { _, _ in load() }.disabled(store.busy)
                if loading { ProgressView("Reading your accounts…") }
                if campaigns && !dashboard["campaigns"].isNull {
                    Text("Lifetime counters for campaign posts published in this period.").font(.caption)
                    if dashboard["campaigns"].array.isEmpty { Text("No campaigns yet.") }
                    ForEach(Array(dashboard["campaigns"].array.enumerated()), id: \.offset) { _, row in
                        ZovaCard {
                            Text(row["name"].string).font(.headline)
                            Text(row["published"].int == 0 ? "No posts published in this period." : "\(row["measured"].int) of \(row["published"].int) published posts measured").font(.caption)
                            if row["published"].int > 0 {
                                ForEach(["views","likes","comments","shares"], id: \.self) { key in
                                    LabeledContent(key.capitalized, value: number(row[key]))
                                }
                            }
                            Button("Open campaign") { selection = Selection(id: row["id"].int) }
                            if !row["posts"].array.isEmpty {
                                DisclosureGroup("Post results") {
                                    ForEach(Array(row["posts"].array.enumerated()), id: \.offset) { _, post in
                                        Text(post["platform"].string.capitalized + " · " + post["text"].string)
                                        Text(number(post["likes"]) + " likes · " + number(post["comments"]) + " comments").font(.caption)
                                    }
                                }
                            }
                        }
                    }
                } else if !dashboard.isNull {
                    let platforms = dashboard["platforms"].object
                    if !platforms.values.contains(where: { $0["connected"].bool }) {
                        ZovaCard { Text("See what connects with your audience").font(.title3.bold()); Text("Connect an account for live results, or paste your figures below."); Button("Connect an account") { store.accountSection = "Social accounts"; store.selectedTab = 3 }.buttonStyle(ZovaPrimary()) }
                    } else {
                        Text("Lifetime results for posts published in this period. Bookings and sales are not measured.").font(.caption).foregroundStyle(.secondary)
                        DisclosureGroup("How to read these results") { Text("Available lifetime counters for a sample of posts published in this period—not growth during the period. Followers are current totals. A dash means a metric is unavailable. Compare the same platform and format.").font(.caption).foregroundStyle(.secondary) }
                        LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: textSize.isAccessibilitySize ? 1 : 2), spacing: 12) {
                            ForEach(metrics, id: \.1) { title, key in
                                ZovaCard { Text(title).font(.caption); Text(number(dashboard["summary"][key])).font(.title.bold()) }
                            }
                        }
                        Text("Platform performance").font(.headline)
                        ForEach(platforms.keys.sorted(), id: \.self) { key in
                            let value = platforms[key] ?? .null
                            if value["connected"].bool {
                                ZovaCard {
                                    HStack { NativePlatformMark(platform: key); Text(value["account"].string).font(.subheadline.bold()) }
                                    NativeAdaptiveRow { ForEach([("Views", "impressions"), ("Engagements", "engagements"), ("Current followers", "followers")], id: \.1) { title, metric in VStack(alignment: .leading) { Text(title).font(.caption2); Text(number(value[metric])).font(.headline) }.frame(maxWidth: .infinity, alignment: .leading) } }
                                    if !value["error"].isNull {
                                        Text("Some results are unavailable.").font(.caption).foregroundStyle(.secondary)
                                        NativeHelpButton(title: "Get performance help", prompt: "Some of my performance results are unavailable.")
                                    }
                                }
                            }
                        }
                        if !dashboard["recommendations"].array.isEmpty {
                            Text("What to try").font(.headline)
                            ForEach(Array(dashboard["recommendations"].array.enumerated()), id: \.offset) { _, row in ZovaCard { Text(row["title"].string).font(.subheadline.bold()); Text(row["detail"].string).font(.callout) } }
                        }
                        Text("Top recent posts").font(.headline)
                        ForEach(Array(dashboard["top_posts"].array.enumerated()), id: \.offset) { _, row in
                            ZovaCard {
                                HStack { NativePlatformMark(platform: row["platform"].string); Text(row["text"].string.isEmpty ? "Media post" : row["text"].string).lineLimit(4).font(.callout) }
                                NativeAdaptiveRow { ForEach(["likes", "comments", "shares", "views"], id: \.self) { key in VStack { Text(key.capitalized).font(.caption2); Text(number(row[key])).font(.caption.bold()) }.frame(maxWidth: .infinity) } }
                                if let url = ProductLinks.external(row["url"].string) { Link("View post ↗", destination: url) }
                            }
                        }
                        Text(dashboard["note"].string).font(.caption).foregroundStyle(.secondary)
                        if let date = ProductLinks.date(dashboard["fetched_at"].string) { Text("Checked " + ProductLinks.displayDate(date, timezone: TimeZone.current.identifier)).font(.caption).foregroundStyle(.secondary) }
                    }
                    NativeField(title: "Ask about your results", text: $question, prompt: "For example: I recorded 3 enquiries from my Friday bouquet post. How should I follow up?", lines: 2)
                    Button("Ask Zova") { Task { await store.perform { let reply = try await store.request("/api/insights", method: "POST", body: .object(["question": .string(question), "days": .integer(days)])); answer = reply["answer"].string } } }.buttonStyle(ZovaPrimary()).disabled(store.busy || question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    if !answer.isEmpty { ZovaCard { Text(answer).textSelection(.enabled) } }
                }
            }.padding(18)
        }.refreshable { await update(refresh: true) }.task(id: store.selectedTab) { if store.selectedTab == 2 { await update() } }
            .onChange(of: store.selectedTab) { _, tab in if tab != 2 { cancelRead() } }
            .onDisappear { cancelRead() }
            .sheet(item: $selection) { NativeCampaignView(initialCampaignID: $0.id).environmentObject(store) }
            .scrollDismissesKeyboard(.interactively)
    }
    private func number(_ value: JSONValue) -> String { value.isNull ? "—" : value.int.formatted() }
    private func load(refresh: Bool = false) { Task { await update(refresh: refresh) } }
    private func cancelRead() { readRevision += 1; readTask?.cancel(); readTask = nil; loading = false }
    private func update(refresh: Bool = false) async {
        cancelRead()
        let revision = readRevision, epoch = store.authority, window = days
        loading = true
        let task = Task { @MainActor in
            defer { if revision == readRevision { loading = false; readTask = nil } }
            do {
                let next = try await store.request("/api/analytics/dashboard?days=\(window)&refresh=\(refresh)")
                guard !Task.isCancelled, revision == readRevision, epoch == store.authority else { return }
                dashboard = next; answer = ""
            } catch {
                if revision == readRevision, epoch == store.authority { store.handle(error) }
            }
        }
        readTask = task
        await task.value
    }
}
