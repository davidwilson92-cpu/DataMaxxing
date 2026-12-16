import SwiftUI

@MainActor
final class NativeProductSession: ObservableObject {
    enum Phase { case opening, retryConnection, signedOut, product }
    let configuration = ZovaConfiguration.bundled
    let api: NativeAPI
    let store: ProductStore
    let social = NativeSignIn()
    @Published var phase: Phase = .opening
    @Published var working = false
    @Published var connectingPlatform: String?
    @Published var message: String?
    @Published var deletionReceipt: URL?
    init() {
        NativeMediaFiles.clear()
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("--test-fresh-install") { try? KeychainVault.clear() }
        if ProcessInfo.processInfo.arguments.contains("--native-fixture") {
            NativeProductFixtures.reset(tiktok: ProcessInfo.processInfo.arguments.contains("--fixture-tiktok"))
            NativeDraftRecovery.remove(owner: "1:0")
            NativeResumeState.saveBrand(0, user: 1); NativeResumeState.saveDraft(nil, user: 1, brand: 0)
            let configuration = URLSessionConfiguration.ephemeral
            configuration.protocolClasses = [NativeProductFixtures.self]
            api = NativeAPI(configuration: .bundled, transport: configuration)
            store = ProductStore(api: api)
            return
        }
        #endif
        api = NativeAPI(configuration: .bundled)
        store = ProductStore(api: api)
    }
    func start() async {
        guard !working else { return }
        working = true; phase = .opening
        defer { working = false }
        #if DEBUG
        let exerciseLogin = ProcessInfo.processInfo.arguments.contains("--fixture-login")
        if ProcessInfo.processInfo.arguments.contains("--native-fixture") && !exerciseLogin {
            try? KeychainVault.save(NativeTokens(access: String(repeating: "a", count: 64), refresh: String(repeating: "r", count: 64), expires: Date().addingTimeInterval(900)))
            do { try await store.start(); phase = .product } catch { message = error.localizedDescription; phase = .signedOut }
            return
        }
        if ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil && !exerciseLogin { phase = .signedOut; return }
        #endif
        await NativeUpgrade.clearLegacyWebDataIfNeeded()
        if !UserDefaults.standard.bool(forKey: "zova-installed") {
            try? KeychainVault.clear(); UserDefaults.standard.set(true, forKey: "zova-installed")
        }
        guard (try? KeychainVault.load()) != nil else { phase = .signedOut; return }
        do {
            async let available: Void = api.ensureAvailable()
            try await store.start()
            try await available
            phase = .product
        }
        catch ZovaFailure.signInRequired { await reauthenticate() }
        catch { message = error.localizedDescription; phase = .retryConnection }
    }
    func login(email: String, password: String) async {
        guard !working else { return }; working = true; message = nil; deletionReceipt = nil
        defer { working = false }
        do {
            try await api.ensureAvailable()
            try await api.login(email: email, password: password)
            await openAuthenticatedAccount()
        } catch { message = error.localizedDescription }
    }
    func openAuthenticatedAccount() async {
        store.signedOut = false
        do { try await store.start(); phase = .product }
        catch ZovaFailure.signInRequired { await reauthenticate() }
        catch { message = error.localizedDescription; phase = .retryConnection }
    }
    func logout() async {
        phase = .opening
        deletionReceipt = nil; store.clear(); await api.logout(); phase = .signedOut
    }
    func reauthenticate() async {
        phase = .opening
        store.clear(preserveRecovery: true); await api.forget(); phase = .signedOut
        message = "Please sign in again. Any unsaved draft is kept securely for the same account."
    }
    func connect(_ platform: String) async {
        await store.perform {
            guard ProductConnections.canConnect(platform, account: self.store.account) else {
                throw ZovaFailure.server(ProductConnections.unavailableMessage(platform))
            }
            self.connectingPlatform = SocialPlatform(rawValue: platform)?.title ?? platform
            defer { self.connectingPlatform = nil }
            try await self.store.save()
            let target = "/connect/\(platform)?workspace=\(self.store.brand)"
            let request = try await self.api.browserHandoff(destination: target)
            guard let url = request.url else { throw ZovaFailure.invalidResponse }
            do {
                let outcome = try await self.social.connect(url: url, destination: target, configuration: self.configuration)
                try await self.store.reloadAccount()
                if outcome == "no_pages" { throw ZovaFailure.server("No Facebook Page was available. Sign in with the Facebook account that manages your Page and allow access to that Page.") }
                if outcome == "connection_failed" { throw ZovaFailure.server("The connection did not finish. Check the account permissions and try again.") }
            } catch ZovaFailure.cancelled { try await self.store.reloadAccount() }
        }
    }
    func returned(_ url: URL) { if social.isActive { social.received(url) } }
}

struct NativeProductRoot: View {
    @StateObject private var session = NativeProductSession()
    @Environment(\.scenePhase) private var scenePhase
    @State private var email = ""
    @State private var password = ""
    private enum Field { case email, password }
    @FocusState private var focused: Field?
    @State private var accountScreen: ZovaAccountScreen?
    @State private var pendingVerification: String?
    @State private var launched = false
    var body: some View {
        ZStack {
            Group {
                switch session.phase {
                case .opening: ZovaDesign.dark.ignoresSafeArea().overlay(ProgressView("Opening Zova…").tint(ZovaDesign.violet).foregroundStyle(.white))
                case .signedOut: welcome
                case .retryConnection:
                    ScrollView {
                        VStack(spacing: 16) {
                            Text(session.message ?? "Unable to verify your account.")
                            Button("Try again") { Task { await session.start() } }.frame(minHeight: 44)
                            Button("Sign out") { Task { await session.logout() } }.frame(minHeight: 44)
                            NativeSupportEmail()
                        }.padding(24)
                    }
                case .product: MembershipRoot(session: session, store: session.store)
                }
            }
            if !launched { ZovaLaunchScreen(ready: session.phase != .opening) { launched = true }.zIndex(1) }
            if scenePhase != .active { ZovaDesign.dark.ignoresSafeArea().overlay(Image("ZovaMark").resizable().scaledToFit().frame(width: 72)).zIndex(2).accessibilityHidden(true) }
        }.sheet(item: $accountScreen) { screen in
            switch screen {
            case .recovery: NativeRecoveryForm(api: session.api, initialEmail: email, openReset: { accountScreen = $0 })
            default: ZovaAccountForm(screen: screen, session: session) { address in
                if !address.isEmpty { email = address }
                accountScreen = nil
                focused = .email
            }
            }
        }.onChange(of: session.phase) { _, phase in
            if phase == .retryConnection { accountScreen = nil }
            if phase == .product {
                email = ""; password = ""
                accountScreen = pendingVerification.map { .verify($0) }
                pendingVerification = nil
            }
        }.task { await session.start() }.onOpenURL { handleLink($0) }
            .onContinueUserActivity(NSUserActivityTypeBrowsingWeb) { if let url = $0.webpageURL { handleLink(url) } }
            .onChange(of: scenePhase) { _, phase in
                if phase == .background { Task { await session.store.perform { try await session.store.save() } } }
                if phase == .active, session.phase == .product { Task { await session.store.perform { try await session.store.reloadAccount() } } }
            }
    }
    private var welcome: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack { Image("ZovaMark").resizable().scaledToFit().frame(width: 40); Text("Zova").font(.largeTitle.bold()) }
                Text("Sign in").font(.largeTitle.bold()).accessibilityAddTraits(.isHeader)
                ZovaAppleButton(session: session, acceptsTerms: false, usePassword: { focused = .email })
                HStack {
                    Rectangle().frame(height: 1).foregroundStyle(.white.opacity(0.18))
                    Text("or use email").font(.footnote).fixedSize()
                    Rectangle().frame(height: 1).foregroundStyle(.white.opacity(0.18))
                }.foregroundStyle(.secondary).accessibilityHidden(true)
                TextField("Email address", text: $email, prompt: Text("Email address").foregroundColor(.white.opacity(0.72)))
                    .textContentType(.username).keyboardType(.emailAddress)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .textFieldStyle(.roundedBorder)
                    .focused($focused, equals: .email).submitLabel(.next)
                    .onSubmit { focused = .password }
                SecureField("Password", text: $password, prompt: Text("Password").foregroundColor(.white.opacity(0.72)))
                    .textContentType(.password).textFieldStyle(.roundedBorder)
                    .focused($focused, equals: .password).submitLabel(.go)
                    .onSubmit { submitCredentials() }
                signInButton
                if let message = session.message { Text(message).font(.callout).accessibilityAddTraits(.updatesFrequently) }
                Button("Forgot password?") { password = ""; accountScreen = .recovery }
                    .frame(minHeight: 44).disabled(session.working)
                Button("Create an account") { password = ""; session.message = nil; accountScreen = .signup }
                    .buttonStyle(.bordered).tint(ZovaDesign.violet).frame(minHeight: 44).disabled(session.working)
                welcomeLinks
                NativeSupportEmail()
                if let receipt = session.deletionReceipt {
                    Link(destination: receipt) {
                        Text("View deletion status").frame(minHeight: 44).contentShape(Rectangle())
                    }
                        .accessibilityIdentifier("deletion-receipt")
                }
                #if DEBUG
                Text(buildLabel).font(.caption).foregroundStyle(.secondary)
                #endif
            }.padding(28).frame(maxWidth: 560)
        }.scrollDismissesKeyboard(.interactively).background(ZovaDesign.dark).foregroundStyle(.white).tint(ZovaDesign.violet).preferredColorScheme(.dark)
    }
    private var canSignIn: Bool {
        !session.working && !email.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !password.isEmpty
    }
    private func handleLink(_ url: URL) {
        guard let screen = ZovaAccountScreen(link: url, base: session.configuration.base) else {
            session.returned(url)
            return
        }
        if case let .verify(token) = screen, session.phase != .product {
            pendingVerification = token
            session.message = "Sign in to the account you want to verify."
        } else {
            accountScreen = screen
        }
    }
    private func submitCredentials() {
        guard canSignIn else { return }
        let enteredEmail = email, enteredPassword = password
        focused = nil
        password = ""
        Task { await session.login(email: enteredEmail, password: enteredPassword) }
    }
    private var signInButton: some View {
        Button(action: submitCredentials) {
            HStack {
                if session.working { ProgressView().tint(.white) }
                Text(session.working ? "Signing in…" : "Sign in")
            }
        }.buttonStyle(ZovaPrimary()).disabled(!canSignIn).accessibilityIdentifier("continue-zova")
    }
    private var welcomeLinks: some View {
        NativeAdaptiveRow(spacing: 24) {
            welcomeLink("Privacy", path: "/privacy-policy")
            welcomeLink("Terms", path: "/terms-of-service")
            welcomeLink("Help", path: "/help")
        }.tint(ZovaDesign.violet)
    }
    private func welcomeLink(_ title: String, path: String) -> some View {
        Button { if let url = try? session.configuration.endpoint(path) { UIApplication.shared.open(url) } } label: { Text(title).frame(minWidth: 44, minHeight: 44).contentShape(Rectangle()) }
    }
    private var buildLabel: String {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? ""
        return "Version \(version) (\(build))"
    }
}

private struct NativeRecoveryForm: View {
    let api: NativeAPI
    let openReset: (ZovaAccountScreen) -> Void
    @State private var resetLink = ""
    @Environment(\.dismiss) private var dismiss
    @State private var email: String
    @State private var working = false
    @State private var sent = false
    @State private var error: String?

    init(api: NativeAPI, initialEmail: String, openReset: @escaping (ZovaAccountScreen) -> Void) {
        self.api = api
        self.openReset = openReset
        _email = State(initialValue: initialEmail)
    }

    var body: some View {
        NavigationStack {
            ZovaAuthSurface {
                if sent {
                    Text("If this email belongs to a Zova account, check your inbox and spam folder for a reset link. It expires in 15 minutes.")
                    SecureField("Paste reset link from email", text: $resetLink, prompt: Text("Paste reset link from email").foregroundColor(.white.opacity(0.72)))
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button("Continue with reset link") {
                        guard let url = URL(string: resetLink),
                              let screen = ZovaAccountScreen(link: url, base: ZovaConfiguration.bundled.base),
                              case .reset = screen else {
                            error = "Paste the complete reset link from your Zova email."
                            return
                        }
                        resetLink = ""
                        openReset(screen)
                    }.disabled(resetLink.isEmpty)
                    if let error { Text(error) }
                } else {
                    TextField("Email address", text: $email, prompt: Text("Email address").foregroundColor(.white.opacity(0.72)))
                        .textContentType(.username).keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button(working ? "Requesting link…" : "Send reset link") {
                        guard !working else { return }
                        working = true
                        error = nil
                        Task {
                            defer { working = false }
                            do {
                                try await api.requestPasswordReset(email: email)
                                sent = true
                            } catch { self.error = error.localizedDescription }
                        }
                    }.buttonStyle(ZovaPrimary()).disabled(working || email.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    if let error { Text(error).accessibilityAddTraits(.updatesFrequently) }
                }
                NativeSupportEmail()
            }.navigationTitle("Reset password")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }
}

struct NativeProductTabs: View {
    @Environment(\.scenePhase) private var scenePhase
    @ObservedObject var session: NativeProductSession
    @EnvironmentObject var store: ProductStore
    @State private var nextMove = false
    @State private var strategy = false
    @State private var keyboard = false
    @State private var support = false
    private let tabs = [(0,"Studio", "square.and.pencil"), (4,"Campaign", "rectangle.stack"), (1,"Schedule", "calendar"), (2,"Performance", "chart.bar"), (3,"Account", "person.crop.circle")]
    var body: some View {
        VStack(spacing: 0) {
            NativeProductPages(session: session, nextMove: $nextMove, strategy: $strategy).id(store.brand)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            if !keyboard {
                HStack(spacing: 0) {
                    ForEach(tabs, id: \.0) { tab in
                        let index = tab.0
                        Button {
                            Task { await store.perform { try await store.save(); store.selectedTab = index } }
                        } label: {
                            VStack(spacing: 5) {
                                Image(systemName: tab.2).font(.system(size: 22))
                                Text(tab.1).font(.caption).dynamicTypeSize(...DynamicTypeSize.large).lineLimit(1)
                                if index == 4 && store.account["billing"]["tier"].string == "basic" {
                                    Text("Premium").font(.caption2).foregroundStyle(ZovaDesign.violet)
                                }
                            }
                                .frame(maxWidth: .infinity, minHeight: 58).foregroundStyle(store.selectedTab == index ? ZovaDesign.violet : .white.opacity(0.8))
                        }.accessibilityLabel(tab.1)
                            .accessibilityHint(index == 4 && store.account["billing"]["tier"].string == "basic" ? "Premium is required to create campaigns. Saved campaigns remain readable." : "")
                            .accessibilityAddTraits(store.selectedTab == index ? .isSelected : [])
                            .accessibilityShowsLargeContentViewer { Label(tab.1, systemImage: tab.2) }
                            .accessibilityIdentifier("tab-" + tab.1).disabled(store.busy)
                    }
                }.padding(.horizontal, 6).background(ZovaDesign.dark.ignoresSafeArea(edges: .bottom))
            }
        }.background(store.selectedTab == 3 ? ZovaDesign.dark : .white).preferredColorScheme(store.selectedTab == 3 ? .dark : .light)
            .tint(ZovaDesign.purple).background(NativeKeyboardDismiss().allowsHitTesting(false))
            .sheet(isPresented: $nextMove) { NativeNextMoveView().environmentObject(store) }
            .sheet(isPresented: $strategy) { NativeNextMoveView(planning: true).environmentObject(store) }
            .sheet(isPresented: $store.showReview) { NativePublishView(mode: store.reviewMode, connect: { await session.connect($0) }).environmentObject(store).interactiveDismissDisabled(store.busy) }
            .sheet(isPresented: $store.needsConsent, onDismiss: { store.resumeConsentedSend = nil }) { NativeAIConsentView().environmentObject(store) }
            .sheet(isPresented: $store.showIntro) { NativeGuideView(introduction: true).environmentObject(store) }
            .sheet(isPresented: $support) { NativeSupportView(store: store) }
            .alert("Zova", isPresented: Binding(get: { store.error != nil }, set: { if !$0 { store.error = nil } })) {
                Button("OK", role: .cancel) { store.error = nil }
                Button("Get help") { store.error = nil; support = true }
            } message: { Text(store.error ?? "") }
            .onChange(of: store.selectedTab) { _, index in
                if index == 0 && scenePhase == .active { Task { await store.showConfirmedResultsOnReturn() } }
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in keyboard = true }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in keyboard = false }
            .task(id: scenePhase) {
                guard scenePhase == .active else { return }
                await store.showConfirmedResultsOnReturn()
                while !Task.isCancelled {
                    await store.refreshConnections()
                    do { try await Task.sleep(for: .seconds(60)) } catch { return }
                }
            }
    }
}

/// Keep edits and scroll positions when moving between tabs. A brand change
/// replaces this container so no other brand's UI state can remain visible.
private struct NativeProductPages: View {
    @ObservedObject var session: NativeProductSession
    @EnvironmentObject var store: ProductStore
    @Binding var nextMove: Bool
    @Binding var strategy: Bool
    @State private var visited: Set<Int> = [0]
    var body: some View {
        ZStack {
            ForEach(visited.sorted(), id: \.self) { index in
                page(index).opacity(store.selectedTab == index ? 1 : 0)
                    .allowsHitTesting(store.selectedTab == index).accessibilityHidden(store.selectedTab != index)
            }
        }.onChange(of: store.selectedTab) { _, index in visited.insert(index) }
    }
    @ViewBuilder private func page(_ index: Int) -> some View {
        switch index {
        case 0: NativeStudioView(nextMove: $nextMove, strategy: $strategy, connectInbox: { await session.connect($0) })
        case 4: NativeCampaignView(embedded: true)
        case 1: NativeScheduleView()
        case 2: NativePerformanceView()
        default: NativeAccountView(session: session, strategy: $strategy)
        }
    }
}
