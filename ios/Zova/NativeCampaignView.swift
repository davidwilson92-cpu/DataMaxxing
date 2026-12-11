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
    @State private var uploadProgress = ""
    @State private var uploadEpoch = -1
    @State private var uploadMediaIDs: [Int] = []
    @State private var uploadOrder = NativeUploadOrder()

    var body: some View {
        NavigationStack {
            Group {
            if !current.isNull && ready && !locked {
                ScrollView {
                    VStack(alignment:.leading,spacing:12) {
                        review
                        if working { ProgressView() }
                        if !message.isEmpty { Text(message).foregroundStyle(.secondary) }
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
                                    if store.account["billing"]["tier"].string == "premium" {
                                        locked = false
                                        loadAttempt += 1
                                    }
                                }) {
                                    PaidPlanChooser(store: store)
                                }
                        } else {
                            Link("Contact support", destination: URL(string: "mailto:support@zova-social.com")!)
                        }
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
                    brief
                }
                if working { ProgressView() }
                if !message.isEmpty { Text(message).foregroundStyle(.secondary) }
                if !ready && !working && !locked && !message.isEmpty {
                    Button("Try again") { loadAttempt += 1 }
                }
            }
            .scrollContentBackground(.hidden)
            }
            }
            .background(Color.white).preferredColorScheme(.light).tint(ZovaDesign.purple)
            .buttonStyle(.borderless)
            .disabled(working)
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
                ToolbarItem(placement: .cancellationAction) { Button {
                    Task { await perform {
                        if ready && current.isNull { try await writer.save(briefPayload,store:store) }
                        if embedded { store.selectedTab = 0 } else { dismiss() }
                    } }
                } label: { Image(systemName:"xmark").frame(minWidth:44,minHeight:44) }.accessibilityLabel("Close campaign").accessibilityIdentifier("close-campaign") }
            }
            .interactiveDismissDisabled(working && !embedded)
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
                    name = partial["name"].string; idea = partial["idea"].string; platforms = Set(partial["platforms"].strings)
                    briefZone = partial["timezone"].string; frequency = partial["frequency"].string
                    count = max(1,partial["count"].int); media = partial["assets"].array
                    if let date = dateFormatter.date(from: partial["start"].string) { start = date }
                }
                writer.restore(briefPayload, revision: saved["revision"].int, restored: !partial.isNull)
                if let id = initialCampaignID { try await reopen(id) }
                ready = true
            } }
            .onChange(of: briefPayload) { _, next in
                if ready && current.isNull { Task { try? await writer.save(next,store:store) } }
            }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.image, .movie], allowsMultipleSelection: true) { result in
                if case .success(let files) = result { Task { await perform { await uploadFiles(files) } } }
            }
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
            if !uploadProgress.isEmpty { ProgressView(uploadProgress).accessibilityLabel(uploadProgress) }
            ForEach(media, id: \.["id"].int) { asset in
                HStack { CampaignMediaTile(asset:asset,height:64).frame(width:64,height:64).clipped(); Text(asset["filename"].string).font(.caption).lineLimit(2); Spacer(); Button {media.removeAll {$0["id"]==asset["id"]}} label:{Image(systemName:"xmark.circle")}.accessibilityLabel("Remove "+asset["filename"].string) }
            }
            if !failedFiles.isEmpty {Button("Retry files") {Task {await perform {try checkUploadRetry(); await uploadFiles(failedFiles.map { $0.0 }, positions: failedFiles.map { $0.1 })}}}}
            if !failedPhotos.isEmpty {Button("Retry remaining files") {Task {await perform {try checkUploadRetry(); await uploadPhotos(failedPhotos.map { $0.0 }, positions: failedPhotos.map { $0.1 })}}}}
            if media.count < 10 {
                PhotosPicker(selection: $photos, maxSelectionCount: 10 - media.count, selectionBehavior: .ordered, matching: .any(of: [.images, .videos])) {
                    Label("Photos and videos", systemImage: "photo.on.rectangle")
                }
                .onChange(of: photos) { _, items in
                    guard !items.isEmpty else { return }
                    Task { await perform {
                        defer { photos = [] }
                        await uploadPhotos(items)
                    } }
                }
                Button("Browse files") { importing = true }
                Button("Saved media", systemImage: "photo.on.rectangle") { savedMedia = true }
            }
        }
        Section("Platforms") {
            ForEach(SocialPlatform.allCases) { p in
                Toggle(p.title, isOn: Binding(get: { platforms.contains(p.rawValue) }, set: { selected in
                    if selected { platforms.insert(p.rawValue) } else { platforms.remove(p.rawValue) }
                }))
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
        allCampaigns:{current = .null; savedExpanded = true; feedback = ""; message = ""},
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
            if calendarView {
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
            if current["posts"].array.isEmpty {
            Section("What would you change?") {
                TextField("Your feedback", text: $feedback, axis: .vertical)
                Button(current["posts"].array.isEmpty ? "Generate plan" : "Update plan") { Task { await perform { try await generate() } } }
            }
            }
            if !current["posts"].array.isEmpty {
                Button("Save posts to Schedule") {
                    Task { await perform {
                        select(try await store.request("/api/campaigns/\(current["id"].int)/accept", method: "POST", body: .object(["revision": current["revision"]])))
                        try await reopen(current["id"].int)
                        message = "Drafts saved. Review each post before publishing."
                    } }
                }
            }
        }
    }
    private func reopen(_ id: Int) async throws {
        select(try await store.request("/api/campaigns/\(id)"))
    }
    private func select(_ row: JSONValue) {
        if current["id"] != row["id"] || selectedDay.isEmpty {
            selectedDay=String((row["dates"].array.map { $0["local"].string }.min() ?? "").prefix(10))
        }
        current = row; feedback = row["feedback"].string
        campaigns.removeAll { $0["id"] == row["id"] }; campaigns.insert(row, at: 0)
    }
    private func checkUploadRetry() throws {
        guard uploadEpoch == store.authority, uploadMediaIDs == media.map({ $0["id"].int }) else { throw ZovaFailure.server("Attachments changed. Choose the remaining files again.") }
    }
    private func uploadFiles(_ files:[URL], positions:[Int]? = nil) async {
        let authority = store.authority; uploadEpoch=authority
        let slots=positions ?? Array(files.indices)
        if positions == nil { failedPhotos=[]; uploadOrder.begin(existingCount:media.count) }
        failedFiles = []
        defer { uploadProgress = ""; if authority == store.authority { uploadMediaIDs=media.map { $0["id"].int } } }
        for (index,file) in files.enumerated() {
            uploadProgress = "Uploading \(index+1) of \(files.count) · \(file.lastPathComponent)"
            guard authority == store.authority else { return }
            let before=media.count
            do {try await upload([file], at: uploadOrder.insertionIndex(for: slots[index]))}
            catch {guard authority == store.authority else { return };failedFiles.append((file,slots[index]));message = "Some uploads were not confirmed. Successful files are kept. Check Saved media before retrying."}
            if authority == store.authority, media.count > before { uploadOrder.didAttach(slot: slots[index]) }
        }
    }
    private func uploadPhotos(_ items:[PhotosPickerItem], positions:[Int]? = nil) async {
        let authority = store.authority; uploadEpoch=authority
        let slots=positions ?? Array(items.indices)
        if positions == nil { failedFiles=[]; uploadOrder.begin(existingCount:media.count) }
        failedPhotos = []
        defer { uploadProgress = ""; if authority == store.authority { uploadMediaIDs=media.map { $0["id"].int } } }
        for (index,item) in items.enumerated() {
            uploadProgress = "Uploading \(index+1) of \(items.count)"
            guard authority == store.authority else { return }
            let before=media.count
            do {
                guard let picked = try await item.loadTransferable(type: PickedMedia.self) else { throw ZovaFailure.server("This file could not be opened.") }
                defer { NativeMediaFiles.remove(picked.url) }
                guard authority == store.authority else { return }
                try await upload([picked.url], at: uploadOrder.insertionIndex(for: slots[index]))
            } catch { guard authority == store.authority else { return }; failedPhotos.append((item,slots[index])); message = "Some uploads were not confirmed. Successful files are kept. Check Saved media before retrying." }
            if authority == store.authority, media.count > before { uploadOrder.didAttach(slot: slots[index]) }
        }
    }
    private func upload(_ files: [URL], at insertionIndex: Int? = nil) async throws {
        let authority = store.authority, brand = store.brand
        guard media.count + files.count <= 10 else { throw ZovaFailure.server("Choose up to ten files.") }
        for url in files {
            guard authority == store.authority else { throw CancellationError() }
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            let mime = UTType(filenameExtension: url.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
            let result = try await store.api.upload(file: url, name: url.lastPathComponent, mime: mime, brand: brand)
            guard authority == store.authority else {throw CancellationError()}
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
        catch let error as ProductError where error.status == 402 && !ready { locked = true }
        catch let error as ProductError where error.code == "ai_permission_required" {
            message = "Your campaign is saved. Allow AI sharing, then generate your plan."; consent = true
        }
        catch { message = error.localizedDescription; if case ZovaFailure.signInRequired = error { store.signedOut = true } }
    }
}
