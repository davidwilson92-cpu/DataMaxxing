import SwiftUI
import UniformTypeIdentifiers
import PhotosUI

struct NativeCampaignView: View {
    var initialCampaignID: Int? = nil
    var embedded = false
    @State private var failedFiles: [(URL, Int)] = []
    @State private var failedPhotos: [(PhotosPickerItem, Int)] = []
    @EnvironmentObject var store: ProductStore
    @State private var showPlans = false
    @Environment(\.dismiss) private var dismiss
    @StateObject private var writer = CampaignBriefWriter()
    @State private var briefZone = TimeZone.current.identifier
    @State private var campaigns: [JSONValue] = []
    @State private var moreCampaigns = false
    @State private var campaignCursor = 0
    @State private var current = JSONValue.null
    @State private var name = ""
    @State private var idea = ""
    @State private var suggested = true
    @State private var sortBy = "Date"
    @State private var calendarView = false
    @State private var selectedDay = ""
    @State private var renaming = false
    @State private var newName = ""
    @State private var feedback = ""
    @State private var platforms: Set<String> = []
    @State private var start = Date().addingTimeInterval(86400)
    @State private var frequency = "daily"
    @State private var count = 4
    @State private var media: [JSONValue] = []
    @State private var importing = false
    @State private var savedMedia = false
    @State private var browsingLibrary = false
    @State private var savedExpanded = false
    @State private var restoredBrief = false
    @State private var photos: [PhotosPickerItem] = []
    @State private var working = false
    @State private var ready = false
    @State private var loadAttempt = 0
    @State private var consent = false
    @State private var locked = false
    @State private var message = ""
    @State private var forwardCampaign: Int?
    @State private var forwardFeedback = ""
    @State private var uploadTask: Task<Void, Never>?
    @State private var uploadProgress = ""
    private var connected: Set<String> { ProductConnections.campaignPlatforms(store.account) }
    private var missingConnections: Bool {
        let targets = Set(current["brief"]["platforms"].strings)
        return connected.isEmpty || !targets.isSubset(of: connected)
    }
    private var connectPrompt: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("Connect a social account", systemImage: "link").font(.title3.bold()).accessibilityAddTraits(.isHeader)
            Text("Connect the platforms you want to use for this brand before creating a campaign. Your saved work stays here.")
            Button("Open Social accounts") {
                if !embedded { dismiss() }
                store.accountSection = "Social accounts"
                store.selectedTab = 3
            }.buttonStyle(ZovaPrimary()).accessibilityIdentifier("campaign-connect")
        }.padding(.vertical, 8)
    }
    @State private var uploadEpoch = -1
    @State private var uploadMediaIDs: [Int] = []
    @State private var uploadOrder = NativeUploadOrder()

    var body: some View {
        NavigationStack {
            campaignScreen
        }
    }

    private var campaignContent: some View {
            Group {
            if !current.isNull && ready && !locked {
                ScrollView {
                    VStack(alignment:.leading,spacing:12) {
                        review
                        if working { ProgressView() }
                        if !message.isEmpty {
                            Text(message).foregroundStyle(.secondary)
                            NativeHelpButton(title: "Get campaign help", prompt: "I need help reviewing my campaign.")
                        }
                    }.padding(.horizontal,16).padding(.vertical,8)
                }.buttonStyle(CampaignControlButtonStyle())
            } else {
            Form {
                if locked {
                    Section("Campaigns · Premium") {
                        Text("Basic includes single posts. Upgrade to Premium to create and automate Campaigns. Saved campaign content and history are retained when you downgrade.")
                        if store.account["billing"]["native_purchases"].bool && store.account["billing"]["provider"].string != "stripe" {
                            Button("Upgrade to Premium") { showPlans = true }
                                .sheet(isPresented: $showPlans, onDismiss: {
                                    if locked && store.account["billing"]["tier"].string == "premium" {
                                        locked = false
                                        loadAttempt += 1
                                    }
                                }) {
                                    PaidPlanChooser(store: store)
                                }
                        }
                        NativeHelpButton(title: "Help with campaign access", category: "Billing", prompt: "Which plan includes Campaigns?")
                    }
                    if !campaigns.isEmpty {
                        Section("Saved campaigns") {
                            ForEach(campaigns, id: \.["id"].int) { row in
                                NavigationLink(campaignName(row)) {
                                    List {
                                        Text("Read only. Campaign actions and publishing require Premium.")
                                        ForEach(Array(row["posts"].array.enumerated()), id: \.offset) { _, post in
                                            VStack(alignment: .leading) { Text(post["platform"].string.capitalized).font(.headline); Text(post["caption"].string) }
                                        }
                                    }.navigationTitle(campaignName(row))
                                }
                            }
                            if moreCampaigns { moreCampaignsButton }
                        }
                    }
                } else if ready {
                    campaignLibrary
                    if connected.isEmpty { Section { connectPrompt } }
                    else { brief }
                }
                if working { ProgressView() }
                if !message.isEmpty {
                    Text(message).foregroundStyle(.secondary)
                    if failedFiles.isEmpty && failedPhotos.isEmpty {
                        NativeHelpButton(title: "Get campaign help", prompt: "I need help creating my campaign.")
                    }
                }
                if !ready && !working && !locked && !message.isEmpty {
                    Button("Try again") { loadAttempt += 1 }
                }
            }
            .scrollContentBackground(.hidden)
            }
            }
    }

    private var campaignPresentation: some View {
        campaignContent
            .background(Color.white).preferredColorScheme(.light).tint(ZovaDesign.purple)
            .buttonStyle(.borderless)
            .disabled(working || uploadTask != nil)
            .safeAreaInset(edge: .bottom) {
                if uploadTask != nil {
                    HStack {
                        ProgressView()
                        Text(uploadProgress).font(.callout).lineLimit(2)
                        Spacer()
                        Button("Cancel upload") { stopUpload() }.frame(minHeight: 44)
                    }.padding(.horizontal).background(.regularMaterial)
                }
            }
            .task(id: uploadProgress) {
                guard !uploadProgress.isEmpty else { return }
                do { try await Task.sleep(for: .seconds(90)) } catch { return }
                if !Task.isCancelled { stopUpload(timedOut: true) }
            }
            .onDisappear { if uploadTask != nil { stopUpload() } }
            .navigationTitle(locked ? "Campaigns · Premium" : current.isNull ? "Campaigns" : campaignName(current))
            .alert("Campaign name", isPresented:$renaming) {
                TextField("Name",text:$newName)
                Button("Cancel",role:.cancel) {}
                Button("Save") {Task {await perform {
                    select(try await store.request("/api/campaigns/\(current["id"].int)/name",method:"POST",body:.object(["revision":current["revision"],"name":.string(newName)])))
                }}}
            }
            .sheet(isPresented: $savedMedia) {
                NativeMediaLibrary(existing: media.map { $0["id"].int }, limit: 10-media.count) { assets in
                    let additions=assets.filter { a in !media.contains { $0["id"] == a["id"] } }
                    guard media.count + additions.count <= 10 else { throw ZovaFailure.server("Choose up to ten files.") }
                    media += additions
                    try await writer.save(briefPayload, store:store)
                }.environmentObject(store)
            }
            .sheet(isPresented: $browsingLibrary) {
                NativeMediaLibrary(existing: [], limit: 0, browsing: true) { _ in }
                    .environmentObject(store)
            }
            .sheet(isPresented: $consent) { NativeAIConsentView().environmentObject(store) }
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Color.white,for:.navigationBar)
            .toolbarBackground(.visible,for:.navigationBar)
            .toolbar {
                if ready && !locked && (!current.isNull || forwardCampaign != nil) {
                    ToolbarItem(placement: .topBarTrailing) {
                        if !current.isNull {
                            Button { backToBrief() } label: { Label("Back", systemImage: "chevron.left") }
                                .accessibilityIdentifier("campaign-back").disabled(working)
                        } else if let id = forwardCampaign {
                            Button { Task { await perform {
                                try await writer.save(briefPayload, store: store)
                                let text = forwardFeedback
                                try await reopen(id)
                                feedback = text
                            } } } label: { Label("Forward", systemImage: "chevron.right") }
                            .accessibilityIdentifier("campaign-forward").disabled(working || uploadTask != nil)
                        }
                    }
                }
                ToolbarItem(placement: .cancellationAction) { Button {
                    if uploadTask != nil { stopUpload() }
                    Task { await perform {
                        if ready && !locked && current.isNull { try await writer.save(briefPayload,store:store) }
                        if embedded { store.selectedTab = 0 } else { dismiss() }
                    } }
                } label: { Image(systemName:"xmark").frame(minWidth:44,minHeight:44) }.accessibilityLabel("Close campaign").accessibilityIdentifier("close-campaign") }
            }
            .interactiveDismissDisabled(working && !embedded)
    }

    private var campaignScreen: some View {
        campaignPresentation
            .task(id: loadAttempt) { await perform {
                let overview = try await store.campaignOverview()
                campaigns = overview.campaigns
                moreCampaigns = campaigns.count == 20
                campaignCursor = campaigns.last?["id"].int ?? 0
                if overview.locked { locked = true; return }
                let saved = overview.brief
                let partial = saved["brief"]
                restoredBrief = !partial.isNull
                if !partial.isNull {
                    suggested = partial["recommend_times"].bool
                    name = partial["name"].string; idea = partial["idea"].string; platforms = Set(partial["platforms"].strings).intersection(connected)
                    briefZone = partial["timezone"].string; frequency = partial["frequency"].string
                    count = max(1,partial["count"].int); media = partial["assets"].array
                    if let date = dateFormatter.date(from: partial["start"].string) { start = date }
                }
                writer.restore(briefPayload, revision: saved["revision"].int, restored: !partial.isNull)
                if let id = initialCampaignID { try await reopen(id) }
                ready = true
            } }
            // Plan changes can arrive while Campaign is already on screen.
            // Keep the saved library and the in-memory edit across the change.
            .onChange(of: store.account["billing"]["tier"].string) { _, tier in
                if tier == "basic" {
                    locked = true
                    writer.cancelPending()
                    if uploadTask != nil { stopUpload() }
                } else if tier == "premium" && locked && !showPlans {
                    locked = false
                    if !ready { loadAttempt += 1 }
                }
            }
            .onChange(of: briefPayload) { _, next in
                if ready && !locked && current.isNull { writer.queue(next, store: store) }
            }
            .onChange(of: connected) { _, available in
                if ready { platforms.formIntersection(available) }
            }
            .onChange(of: store.selectedTab) { previous, next in
                if previous == 4 && next != 4 && ready && !locked && current.isNull {
                    Task { try? await writer.save(briefPayload, store: store) }
                }
            }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.image, .movie], allowsMultipleSelection: true) { result in
                if case .success(let files) = result { startUpload { await uploadFiles(files) } }
            }
    }
    private var campaignLibrary: some View {
        Section {
            VStack(alignment: .leading, spacing: 0) {
                NativeAdaptiveRow(spacing: 12) {
                    Button {
                        savedExpanded.toggle()
                    } label: {
                        HStack(spacing: 6) {
                            Text("Saved campaigns")
                            Image(systemName: savedExpanded ? "chevron.up" : "chevron.down").font(.caption)
                        }.frame(minHeight: 44).contentShape(Rectangle())
                    }
                    .accessibilityIdentifier("campaign-library-toggle")
                    .accessibilityValue(savedExpanded ? "Expanded" : "Collapsed")
                    Spacer(minLength: 0)
                    Button { browsingLibrary = true } label: {
                        Label("Saved files", systemImage: "folder").frame(minHeight: 44).contentShape(Rectangle())
                    }.accessibilityIdentifier("campaign-library-files")
                }.font(.subheadline.weight(.semibold))
                if savedExpanded {
                    Divider().overlay(Color.white.opacity(0.3))
                    if campaigns.isEmpty {
                        Text("Your saved campaigns will appear here.").font(.callout).padding(.vertical, 12)
                    }
                    ForEach(campaigns, id: \.["id"].int) { item in
                        Button {
                            Task { await perform { try await writer.save(briefPayload, store: store); try await reopen(item["id"].int) } }
                        } label: {
                            HStack {
                                Text(campaignName(item)).multilineTextAlignment(.leading)
                                Spacer()
                                Image(systemName: "chevron.right").font(.caption)
                            }.frame(minHeight: 44).contentShape(Rectangle())
                        }.accessibilityIdentifier("saved-campaign-\(item["id"].int)")
                    }
                    if moreCampaigns { moreCampaignsButton }
                }
            }.padding(.horizontal, 14).padding(.vertical, 4)
                .foregroundStyle(.white).tint(.white).buttonStyle(CampaignControlButtonStyle())
                .background(ZovaDesign.hero, in: RoundedRectangle(cornerRadius: 12))
                .listRowInsets(EdgeInsets()).listRowSeparator(.hidden)
        }
    }
    private var moreCampaignsButton: some View {
        Button("Load more campaigns") {
            Task { await perform {
                let rows = try await store.request("/api/campaigns?limit=20&before=\(campaignCursor)").array
                let existing = Set(campaigns.map { $0["id"].int })
                campaigns += rows.filter { !existing.contains($0["id"].int) }
                moreCampaigns = rows.count == 20
                campaignCursor = rows.last?["id"].int ?? campaignCursor
            } }
        }.disabled(working).frame(minHeight: 44)
    }
    @ViewBuilder private var brief: some View {
        Section {
            VStack(alignment: .leading, spacing: 14) {
                Text(restoredBrief ? "Continue your campaign" : "Start a campaign")
                    .font(.largeTitle.weight(.bold)).foregroundStyle(ZovaDesign.ink)
                    .accessibilityAddTraits(.isHeader)
                Text("Describe what you’re promoting. Zova will draft a series of posts for you to review.")
                    .font(.body).foregroundStyle(.secondary)
                VStack(alignment: .leading, spacing: 6) {
                    Text("Campaign name").font(.headline)
                    TextField("e.g. Summer launch",text:$name).textFieldStyle(.roundedBorder)
                        .accessibilityLabel("Campaign name")
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text("What are you promoting?").font(.headline)
                    TextEditor(text: $idea).frame(minHeight: 92).padding(5)
                        .scrollContentBackground(.hidden).background(Color.white)
                        .overlay(RoundedRectangle(cornerRadius:8).stroke(ZovaDesign.line))
                        .accessibilityLabel("Campaign brief")
                }
            }.padding(.vertical, 6)
        }.listRowBackground(ZovaDesign.pale.opacity(0.65))
        Section("Campaign media") {
            if !failedPhotos.isEmpty || !failedFiles.isEmpty {
                Text("Some files didn’t upload. Check Saved media before retrying.").font(.callout)
                NativeHelpButton(title: "Get upload help", prompt: "My campaign upload failed.")
            }
            ForEach(media, id: \.["id"].int) { asset in
                HStack { CampaignMediaTile(asset:asset,height:64).frame(width:64,height:64).clipped(); Text(asset["filename"].string).font(.caption).lineLimit(2); Spacer(); Button {media.removeAll {$0["id"]==asset["id"]}} label:{Image(systemName:"xmark.circle")}.accessibilityLabel("Remove "+asset["filename"].string) }
            }
            if !failedFiles.isEmpty {Button("Retry files") {startUpload { try checkUploadRetry(); await uploadFiles(failedFiles.map { $0.0 }, positions: failedFiles.map { $0.1 }) }}}
            if !failedPhotos.isEmpty {Button("Retry remaining files") {startUpload { try checkUploadRetry(); await uploadPhotos(failedPhotos.map { $0.0 }, positions: failedPhotos.map { $0.1 }) }}}
            if media.count < 10 {
                PhotosPicker(selection: $photos, maxSelectionCount: 10 - media.count, selectionBehavior: .ordered, matching: .any(of: [.images, .videos])) {
                    Label("Photos and videos", systemImage: "photo.on.rectangle")
                }
                .onChange(of: photos) { _, items in
                    guard !items.isEmpty else { return }
                    photos = []
                    startUpload { await uploadPhotos(items) }
                }
                Button("Browse files") { importing = true }
                Button("Saved media", systemImage: "photo.on.rectangle") { savedMedia = true }
            }
        }
        Section("Platforms") {
            ForEach(SocialPlatform.allCases) { p in
                if connected.contains(p.rawValue) {
                    Toggle(p.title, isOn: Binding(get: { platforms.contains(p.rawValue) }, set: { selected in
                        if selected { platforms.insert(p.rawValue) } else { platforms.remove(p.rawValue) }
                    }))
                } else {
                    HStack { Text(p.title); Spacer(); Text("Not connected").foregroundStyle(.secondary) }
                }
            }
        }
        Section {
            Picker("Timing", selection:$suggested) { Text("Zova’s suggested times").tag(true);Text("Choose my time").tag(false) }
            DatePicker("First post", selection: $start, in: Date()..., displayedComponents:suggested ? [.date] : [.date,.hourAndMinute]).environment(\.timeZone, dateFormatter.timeZone)
            Picker("Frequency", selection: $frequency) { Text("Daily").tag("daily"); Text("Weekly").tag("weekly") }
            Stepper("\(count) posts", value: $count, in: 1...10)
        }
        if !writer.note.isEmpty { Text(writer.note).font(.caption).foregroundStyle(.secondary) }
        if let buildGuidance { Text(buildGuidance).font(.footnote).foregroundStyle(.secondary) }
        Button("Build campaign") { Task { await perform { try await build() } } }
            .buttonStyle(ZovaPrimary())
            .disabled(buildGuidance != nil)
    }
    private var buildGuidance: String? {
        if name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return "Give your campaign a name to get started." }
        if name.count > 80 { return "Keep the campaign name to 80 characters." }
        if idea.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return "Add a brief so Zova knows what to promote." }
        if !platforms.isSubset(of: connected) { return "Reconnect the selected accounts before continuing." }
        if platforms.isEmpty { return "Choose at least one platform." }
        if count < platforms.count { return "Plan at least one post per selected platform." }
        return nil
    }
    private var positions: [Int] {
        let posts=current["posts"].array, dates=current["dates"].array
        func key(_ i:Int)->String {
            if sortBy=="Platform"{return posts[i]["platform"].string}
            if sortBy=="Media type"{return campaignAssets(current,posts[i]).first?["kind"].string ?? "text"}
            return ""
        }
        return posts.indices.filter { !calendarView || dates[$0]["local"].string.hasPrefix(selectedDay) }
            .sorted { (key($0), dates[$0]["local"].string,$0) < (key($1),dates[$1]["local"].string,$1) }
    }
    @ViewBuilder private var review: some View {
        CampaignActionsView(row:current,working:working,calendarView:$calendarView,sortBy:$sortBy,
        allCampaigns:{ backToBrief(); savedExpanded = true },
        rename:{newName=campaignName(current);renaming=true},refresh:{
            await perform {try await reopen(current["id"].int)}
        },request:{path,body in
            var succeeded=false
            await perform {
                select(try await store.request(path,method:"POST",body:body))
                message="Saved. Nothing has been published."
                succeeded=true
            }
            return succeeded
        }).id(current["id"].int)
            if !current["publication_summary"]["text"].string.isEmpty { Text(current["publication_summary"]["text"].string).font(.caption).accessibilityIdentifier("campaign-publication-summary") }
            if current["posts"].array.isEmpty {
                if working { Text("Preparing your campaign plan…").font(.headline) }
                else { Text("No posts yet").font(.title2.bold()).accessibilityAddTraits(.isHeader)
                    Text("Generate a plan to see previews and dates here.").foregroundStyle(.secondary) }
            } else if calendarView {
                CampaignCalendar(days:current["dates"].array.map {String($0["local"].string.prefix(10))},platforms:current["posts"].array.map {$0["platform"].string},selected:$selectedDay)
                    .id(current["id"].int)
            }
        LazyVStack(alignment:.leading,spacing:16) {
            ForEach(positions, id: \.self) { index in
                let post=current["posts"].array[index]
                VStack(alignment: .leading, spacing: 6) {
                    let slot=current["dates"].array[index],zone=current["brief"]["timezone"].string
                    CampaignStrip(platform:post["platform"].string,date:ProductLinks.displayDate(ProductLinks.date(slot["utc"].string) ?? start,timezone:zone)+" · "+zone)
                    ForEach(campaignAssets(current,post),id:\.["id"].int){asset in CampaignMediaTile(asset:asset)}
                    Text(post["caption"].string)
                    if !post["timing_warning"].string.isEmpty {
                        Label(post["timing_warning"].string, systemImage: "calendar.badge.exclamationmark").font(.callout)
                    }
                    if !post["recovery_note"].string.isEmpty { Text(post["recovery_note"].string).font(.caption).foregroundStyle(.secondary) }
                    if !slot["reason"].string.isEmpty {Text(slot["reason"].string).font(.caption).foregroundStyle(.secondary)}
                    HStack(spacing:8) {
                    if current["draft_ids"].array.isEmpty || post["editable"].bool {
                        CampaignPostEditor(row: current, index: index, errorMessage: message, working: working) { body in
                            await perform {
                                select(try await store.request("/api/campaigns/\(current["id"].int)/posts/\(index)", method: "POST", body: body))
                            }
                        }.id("\(current["id"].int)-\(current["revision"].int)-\(post["draft_revision"].int)-\(index)")
                    }
                    if !post["status"].string.isEmpty { Text(post["status_label"].string.isEmpty ? post["status"].string.capitalized : post["status_label"].string).font(.caption).foregroundStyle(.secondary) }
                        Spacer(minLength:0)
                    if index < current["draft_ids"].array.count && post["status"].string != "removed" {
                        Button("Open in Studio") {
                            Task { await perform { if store.dirty { try await store.save() }; try await store.openDraft(current["draft_ids"].array[index].int); store.selectedTab = 0; dismiss() } }
                        }
                    }
                    }.font(.subheadline).buttonStyle(CampaignControlButtonStyle())
                    if !post["schedule"].isNull, index < current["dates"].array.count {
                        CampaignTimeEditor(when: current["dates"].array[index]["utc"].string, zone: current["brief"]["timezone"].string) { local in
                            await perform {
                                _ = try await store.request("/api/schedules/\(post["schedule"]["id"].int)/reschedule", method: "POST",
                                    body: .object(["scheduled_local":.string(local), "timezone":current["brief"]["timezone"],
                                                   "expected_updated_at":post["schedule"]["updated_at"]]))
                                try await reopen(current["id"].int)
                            }
                        }.id(post["schedule"]["updated_at"].string)
                    }
                    if post["status"].string == "scheduled" {
                        Button("Unschedule to edit") { Task { await perform {
                            _ = try await store.request("/api/schedules/drafts/\(current["draft_ids"].array[index].int)/edit", method: "POST", body: .object(["revision":post["draft_revision"]]))
                            try await reopen(current["id"].int)
                        } } }
                    }
                }.padding(12).background(Color.white,in:RoundedRectangle(cornerRadius:14))
                    .overlay(RoundedRectangle(cornerRadius:14).stroke(ZovaDesign.line))
            }
        }
        if current["draft_ids"].array.isEmpty {
            if missingConnections {
                connectPrompt
            } else {
                VStack(alignment: .leading, spacing: 12) {
                    Text("Give feedback").font(.title3.bold()).accessibilityAddTraits(.isHeader)
                    TextField("What would you change? (optional)", text: $feedback, axis: .vertical)
                        .lineLimit(2...6).padding(12).background(Color.white, in: RoundedRectangle(cornerRadius: 12))
                        .overlay(RoundedRectangle(cornerRadius: 12).stroke(ZovaDesign.line))
                        .accessibilityLabel("Your feedback")
                    Button(current["posts"].array.isEmpty ? "Generate plan" : "Update plan") {
                        Task { await perform { try await generate() } }
                    }.buttonStyle(ZovaPrimary()).accessibilityIdentifier("campaign-generate")
                }.padding(16).background(ZovaDesign.pale, in: RoundedRectangle(cornerRadius: 16))
            }
            if !current["posts"].array.isEmpty {
                Text("These posts will appear as drafts in Schedule. Review each one in Studio before scheduling or publishing.")
                    .font(.callout).foregroundStyle(.secondary)
                Button("Save posts as drafts") {
                    Task { await perform {
                        select(try await store.request("/api/campaigns/\(current["id"].int)/accept", method: "POST", body: .object(["revision": current["revision"]])))
                        try await reopen(current["id"].int)
                        message = "Drafts saved. Review each post before publishing."
                    } }
                }.buttonStyle(ZovaPrimary()).disabled(missingConnections)
            }
        }
    }
    private func backToBrief() {
        forwardCampaign = current["id"].int
        forwardFeedback = feedback
        current = .null
        feedback = ""
        message = ""
    }
    private func reopen(_ id: Int) async throws {
        select(try await store.request("/api/campaigns/\(id)"))
    }
    private func select(_ row: JSONValue) {
        if current["id"] != row["id"] || selectedDay.isEmpty {
            selectedDay=String((row["dates"].array.map { $0["local"].string }.min() ?? "").prefix(10))
        }
        forwardCampaign = nil
        current = row; feedback = row["feedback"].string
        campaigns.removeAll { $0["id"] == row["id"] }; campaigns.insert(row, at: 0)
    }
    @MainActor private func startUpload(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !working, uploadTask == nil else { return }
        message = ""
        uploadTask = Task { @MainActor in
            do { try Task.checkCancellation(); try await operation() }
            catch { if !Task.isCancelled { message = error.localizedDescription } }
            if !Task.isCancelled { uploadTask = nil; uploadProgress = "" }
        }
    }
    private func stopUpload(timedOut: Bool = false) {
        uploadTask?.cancel()
        uploadTask = nil
        uploadProgress = ""
        message = (timedOut ? "Upload timed out. " : "Upload stopped. ") + "Attached files are kept. Check Saved media before selecting remaining files."
    }
    private func checkUploadRetry() throws {
        guard uploadEpoch == store.authority, uploadMediaIDs == media.map({ $0["id"].int }) else { throw ZovaFailure.server("Attachments changed. Choose the remaining files again.") }
    }
    private func uploadFiles(_ files:[URL], positions:[Int]? = nil) async {
        let authority = store.authority; uploadEpoch=authority
        let slots=positions ?? Array(files.indices)
        if positions == nil { failedPhotos=[]; uploadOrder.begin(existingCount:media.count) }
        failedFiles = []
        defer { if !Task.isCancelled && authority == store.authority { uploadMediaIDs=media.map { $0["id"].int } } }
        for (index,file) in files.enumerated() {
            guard !Task.isCancelled else { return }
            uploadProgress = "Uploading \(index+1) of \(files.count) · \(file.lastPathComponent)"
            guard !Task.isCancelled, authority == store.authority else { return }
            let before=media.count
            do {try await upload([file], at: uploadOrder.insertionIndex(for: slots[index]))}
            catch {guard !Task.isCancelled, authority == store.authority else { return };failedFiles.append((file,slots[index]));message = error.localizedDescription + " Successful files are kept. Check Saved media before retrying."}
            if !Task.isCancelled, authority == store.authority, media.count > before { uploadOrder.didAttach(slot: slots[index]) }
        }
    }
    private func uploadPhotos(_ items:[PhotosPickerItem], positions:[Int]? = nil) async {
        let authority = store.authority; uploadEpoch=authority
        let slots=positions ?? Array(items.indices)
        if positions == nil { failedFiles=[]; uploadOrder.begin(existingCount:media.count) }
        failedPhotos = []
        defer { if !Task.isCancelled && authority == store.authority { uploadMediaIDs=media.map { $0["id"].int } } }
        for (index,item) in items.enumerated() {
            guard !Task.isCancelled else { return }
            uploadProgress = "Uploading \(index+1) of \(items.count)"
            guard !Task.isCancelled, authority == store.authority else { return }
            let before=media.count
            do {
                guard let picked = try await item.loadTransferable(type: PickedMedia.self) else { throw ZovaFailure.server("This file could not be opened.") }
                defer { NativeMediaFiles.remove(picked.url) }
                guard !Task.isCancelled, authority == store.authority else { return }
                try await upload([picked.url], at: uploadOrder.insertionIndex(for: slots[index]))
            } catch { guard !Task.isCancelled, authority == store.authority else { return }; failedPhotos.append((item,slots[index])); message = error.localizedDescription + " Successful files are kept. Check Saved media before retrying." }
            if !Task.isCancelled, authority == store.authority, media.count > before { uploadOrder.didAttach(slot: slots[index]) }
        }
    }
    private func upload(_ files: [URL], at insertionIndex: Int? = nil) async throws {
        let authority = store.authority, brand = store.brand
        guard media.count + files.count <= 10 else { throw ZovaFailure.server("Choose up to ten files.") }
        for url in files {
            guard !Task.isCancelled, authority == store.authority else { throw CancellationError() }
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            let mime = UTType(filenameExtension: url.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
            var converted: URL?
            if ["image/heic", "image/heif", "image/heic-sequence", "image/heif-sequence"].contains(mime) {
                converted = try await Task.detached(priority: .userInitiated) { try NativeMediaFiles.compatibleImage(url) }.value
            }
            defer { NativeMediaFiles.remove(converted) }
            guard !Task.isCancelled, authority == store.authority else { throw CancellationError() }
            let result = try await store.api.upload(file: converted ?? url, name: converted == nil ? url.lastPathComponent : url.deletingPathExtension().lastPathComponent + ".jpg", mime: converted == nil ? mime : "image/jpeg", brand: brand)
            guard !Task.isCancelled, authority == store.authority else {throw CancellationError()}
            media.insert(contentsOf: result["assets"].array, at: min(max(0,insertionIndex ?? media.count),media.count))
            do {try await writer.save(briefPayload,store:store)} catch { message = "File uploaded. Brief save failed. "+error.localizedDescription }
        }
    }
    private var dateFormatter: DateFormatter {
        let date = DateFormatter()
        date.locale = Locale(identifier: "en_US_POSIX"); date.timeZone = TimeZone(identifier: briefZone) ?? .current; date.dateFormat = "yyyy-MM-dd'T'HH:mm"
        return date
    }
    private var briefPayload: JSONValue {
        let scheduled = dateFormatter.string(from:start)
        return .object(["name":.string(name),"recommend_times":.bool(suggested),"idea": .string(idea), "platforms": .strings(platforms.sorted()), "media": .array(media.map { $0["id"] }),
                                      "start": .string(suggested ? String(scheduled.prefix(10))+"T23:00" : scheduled), "timezone": .string(briefZone),
                                      "frequency": .string(frequency), "count": .integer(count)])
    }
    private func build() async throws {
        if let buildGuidance { throw ZovaFailure.server(buildGuidance) }
        var body = briefPayload
        try await writer.save(body,store:store)
        body["brief_revision"] = .integer(writer.revision)
        select(try await store.request("/api/campaigns", method: "POST", body: body))
        name = ""; idea = ""; media = []; platforms = []; suggested = true; count = 4; frequency = "daily"
        restoredBrief = false
        briefZone = TimeZone.current.identifier; start = Date().addingTimeInterval(86400)
        writer.restore(briefPayload,revision:writer.revision+1,restored:false)
        try await generate()
    }
    private func generate() async throws {
        select(try await store.request("/api/ai/campaigns/\(current["id"].int)/plan", method: "POST",
                                       body: .object(["revision": current["revision"], "feedback": .string(feedback)])))
    }
    @MainActor private func perform(_ work: () async throws -> Void) async {
        guard !working else { return }; working = true; message = ""
        defer { working = false }
        do { try await work() }
        catch let error as ProductError where error.status == 402 {
            locked = true
            writer.cancelPending()
        }
        catch let error as ProductError where error.code == "ai_permission_required" {
            message = "Your campaign is saved. Allow AI sharing, then generate your plan."; consent = true
        }
        catch { message = error.localizedDescription; if case ZovaFailure.signInRequired = error { store.signedOut = true } }
    }
}
