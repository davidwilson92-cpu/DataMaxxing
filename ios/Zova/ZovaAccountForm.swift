import AuthenticationServices
import SafariServices
import SwiftUI

enum ZovaAccountScreen: Identifiable, Hashable {
    case signup, recovery, reset(String), verify(String)
    var id: Self { self }

    init?(link: URL, base: URL) {
        guard link.scheme == "https", link.host == base.host, link.port == base.port,
              link.user == nil, link.password == nil, link.query == nil,
              let fragment = link.fragment, fragment.hasPrefix("token=") else { return nil }
        let token = String(fragment.dropFirst(6))
        guard token.utf8.count == 43, token.utf8.allSatisfy({
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 95
        }) else { return nil }
        switch link.path {
        case "/reset-password": self = .reset(token)
        case "/verify-email": self = .verify(token)
        default: return nil
        }
    }
}

struct ZovaAppleButton: View {
    @ObservedObject var session: NativeProductSession
    let acceptsTerms: Bool
    let usePassword: () -> Void
    private struct PendingAppleSignup {
        let token: String
        let nonce: String
    }
    @State private var pendingSignup: PendingAppleSignup?
    @State private var pendingLink: PendingAppleSignup?
    @State private var linkPassword = ""
    @State private var nonce: String?
    @State private var attempt = 0
    @State private var problem: String?
    @State private var showingFailure = false

    @Environment(\.scenePhase) private var scenePhase
    @State private var authorizing = false
    @State private var requestNonce: String?
    @State private var showingNextStep = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            SignInWithAppleButton(.continue) { request in
                authorizing = true
                problem = nil
                requestNonce = nonce
                request.requestedScopes = [.email]
                request.nonce = requestNonce
            } onCompletion: { result in
                authorizing = false
                guard let challenge = requestNonce else { return }
                nonce = nil; requestNonce = nil
                do {
                    let authorization = try result.get()
                    guard let credential = authorization.credential as? ASAuthorizationAppleIDCredential,
                          let bytes = credential.identityToken,
                          let token = String(data: bytes, encoding: .utf8) else { throw ZovaFailure.invalidResponse }
                    Task { await finish(PendingAppleSignup(token: token, nonce: challenge), consent: acceptsTerms) }
                } catch let error as ASAuthorizationError where error.code == .canceled {
                    problem = nil; attempt += 1
                } catch { problem = error.localizedDescription; showingFailure = true; attempt += 1 }
            }.signInWithAppleButtonStyle(.white).frame(height: 48)
                .disabled(nonce == nil || session.working || authorizing)
            if let problem, !showingNextStep {
                Text(problem).font(.callout).accessibilityAddTraits(.updatesFrequently)
                if nonce == nil && !session.working {
                    Button("Retry Apple sign-in") { attempt += 1 }
                }
            }
        }.sheet(isPresented: $showingNextStep, onDismiss: {
            pendingSignup = nil; pendingLink = nil; linkPassword = ""; attempt += 1
        }) {
            NavigationStack {
                ZovaAuthSurface {
                    if let pendingLink {
                        Text("You already have a Zova account with this email.").font(.headline)
                        Text("Confirm your Zova password once to connect Apple and keep your existing content. Next time, just use Apple.")
                        SecureField("Zova password", text: $linkPassword).textContentType(.password)
                        Button("Connect Apple and sign in") {
                            let password = linkPassword; linkPassword = ""
                            Task { await finish(pendingLink, consent: false, password: password) }
                        }.buttonStyle(ZovaPrimary()).disabled(linkPassword.isEmpty || session.working)
                        Button("Forgot password? Use email sign-in") {
                            showingNextStep = false; usePassword()
                        }.frame(minHeight: 44).disabled(session.working)
                    } else if let pendingSignup {
                        Text("One last step").font(.title2.bold())
                        Text("By choosing Agree and create account, you accept Zova’s Terms of Service and Privacy Policy.")
                        NativeAdaptiveRow {
                            Link("Terms of Service", destination: session.configuration.base.appendingPathComponent("terms-of-service"))
                            Link("Privacy Policy", destination: session.configuration.base.appendingPathComponent("privacy-policy"))
                        }.font(.footnote)
                        Button("Agree and create account") {
                            Task { await finish(pendingSignup, consent: true) }
                        }.buttonStyle(ZovaPrimary()).disabled(session.working)
                    }
                    if session.working { ProgressView("Signing in…") }
                    if let problem { Text(problem).accessibilityAddTraits(.updatesFrequently) }
                }.navigationTitle(pendingLink == nil ? "Create account" : "Connect Apple")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar { Button("Cancel") { problem = nil; showingNextStep = false }.disabled(session.working) }
            }.interactiveDismissDisabled(session.working)
        }.alert("Apple sign-in couldn’t finish", isPresented: $showingFailure) {
            Button("Sign in with email") { usePassword() }
            Button("Close", role: .cancel) {}
        } message: { Text(problem ?? "Please try again.") }
        .task(id: attempt) {
            // Server challenges expire after five minutes. Refresh while idle, never
            // replace the challenge attached to an Apple request in progress.
            while !Task.isCancelled {
                guard pendingSignup == nil && pendingLink == nil && !authorizing else { return }
                do {
                    nonce = nil
                    let fresh = try await session.api.appleChallenge()
                    guard !Task.isCancelled, !authorizing else { return }
                    nonce = fresh
                    try await Task.sleep(for: .seconds(240))
                } catch is CancellationError { return }
                catch {
                    guard !Task.isCancelled else { return }
                    nonce = nil; problem = error.localizedDescription; return
                }
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && !authorizing && pendingSignup == nil && pendingLink == nil {
                nonce = nil; attempt += 1
            }
        }
    }

    @MainActor private func finish(_ signup: PendingAppleSignup, consent: Bool, password: String? = nil) async {
        guard !session.working else { return }
        session.working = true; problem = nil
        defer { session.working = false }
        do {
            try await session.api.appleLogin(token: signup.token, nonce: signup.nonce, acceptsTerms: consent, linkPassword: password)
        } catch let link as AppleAccountLinkRequired {
            pendingSignup = nil; pendingLink = signup; showingNextStep = true
            problem = password == nil ? nil : link.message
            return
        } catch ZovaFailure.server(let detail) where !consent && detail.hasPrefix("Choose Create an account") {
            // The server rolls back its challenge claim until the new account has consent.
            pendingSignup = signup; showingNextStep = true
            return
        } catch {
            pendingSignup = nil; pendingLink = nil; showingNextStep = false; problem = error.localizedDescription; showingFailure = true; attempt += 1
            return
        }
        pendingSignup = nil; pendingLink = nil; showingNextStep = false
        await session.openAuthenticatedAccount()
    }
}

struct ZovaAccountForm: View {
    private enum Policy: String, Identifiable {
        case terms = "terms-of-service"
        case privacy = "privacy-policy"
        var id: Self { self }
    }
    @State private var policy: Policy?
    let screen: ZovaAccountScreen
    @ObservedObject var session: NativeProductSession
    let returnToSignIn: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var email = ""
    @State private var password = ""
    @State private var confirmation = ""
    @State private var terms = false
    @State private var working = false
    @State private var message: String?
    @State private var finished = false

    private var title: String {
        switch screen {
        case .signup: return "Create an account"
        case .verify: return "Verify email"
        default: return "Reset password"
        }
    }
    var body: some View {
        NavigationStack {
            ZovaAuthSurface {
                if screen == .signup {
                    Button("Already have an account? Sign in") { returnToSignIn(email) }
                        .frame(minHeight: 44).disabled(working || session.working)
                }
                if !finished {
                    if screen == .signup {
                        ZovaAppleButton(session: session, acceptsTerms: false, usePassword: { returnToSignIn(email) }).disabled(working)
                        Text("Or use email").font(.headline)
                        TextField("Name", text: $name, prompt: Text("Name").foregroundColor(.white.opacity(0.72))).textContentType(.name)
                        TextField("Email address", text: $email, prompt: Text("Email address").foregroundColor(.white.opacity(0.72))).textContentType(.emailAddress)
                            .keyboardType(.emailAddress).textInputAutocapitalization(.never).autocorrectionDisabled()
                    }
                    switch screen {
                    case .signup, .reset:
                        SecureField("New password", text: $password, prompt: Text("New password").foregroundColor(.white.opacity(0.72))).textContentType(.newPassword)
                        SecureField("Confirm password", text: $confirmation, prompt: Text("Confirm password").foregroundColor(.white.opacity(0.72))).textContentType(.newPassword)
                        Text("Use at least 10 characters.").font(.footnote).foregroundStyle(.secondary)
                    default: EmptyView()
                    }
                    if screen == .signup {
                        Toggle("I agree to the Terms and Privacy Policy", isOn: $terms)
                            .tint(ZovaDesign.purple).accessibilityIdentifier("signup-consent")
                        NativeAdaptiveRow {
                            Button("Terms of Service") { policy = .terms }.frame(minHeight: 44)
                            Button("Privacy Policy") { policy = .privacy }.frame(minHeight: 44)
                        }.font(.footnote)
                    }
                    Button { Task { await submit() } } label: {
                        HStack { if working { ProgressView().tint(.white) }; Text(title) }
                    }.buttonStyle(ZovaPrimary()).disabled(!ready || working || session.working)
                        .accessibilityIdentifier("account-form-submit")

                }
                if let message { Text(message).font(.callout).accessibilityAddTraits(.updatesFrequently) }

            }.navigationTitle(title)
                .toolbar { Button(finished ? "Done" : "Close") { dismiss() }.disabled(working) }
        }.interactiveDismissDisabled(working)
            .sheet(item: $policy) { page in
                ZovaPolicyPage(url: session.configuration.base.appendingPathComponent(page.rawValue))
            }
    }
    private var ready: Bool {
        if case .verify = screen { return true }
        return (10...256).contains(password.count) && password == confirmation
            && (screen != .signup || (terms && !name.isEmpty && !email.isEmpty))
    }
    @MainActor private func submit() async {
        guard ready, !working else { return }
        working = true
        defer { working = false }
        do {
            switch screen {
            case .signup:
                try await session.api.accountForm(path: "/signup", fields: ["name": name, "email": email,
                    "password": password, "password_confirmation": confirmation, "accept_terms": "yes"])
                await session.login(email: email, password: password)
                message = session.phase == .product ? nil : "Account created. " + (session.message ?? "Please sign in to continue.")
            case let .reset(token):
                try await session.api.accountForm(path: "/reset-password", fields: ["token": token,
                    "password": password, "confirmation": confirmation])
                message = "Password updated. Sign in with your new password."
            case let .verify(token):
                try await session.api.accountForm(path: "/verify-email", fields: ["token": token])
                message = "Your email address is verified."
            case .recovery: return
            }
            finished = true
            password = ""; confirmation = ""
        } catch { message = error.localizedDescription }
    }
}

struct ZovaAuthSurface<Content: View>: View {
    @ViewBuilder let content: () -> Content
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                content()
            }
            .textFieldStyle(.roundedBorder)
            .frame(maxWidth: 560)
            .padding(24)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .background(ZovaDesign.dark)
        .foregroundStyle(.white)
        .tint(ZovaDesign.violet)
        .preferredColorScheme(.dark)
    }
}

private struct ZovaPolicyPage: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> SFSafariViewController {
        SFSafariViewController(url: url)
    }
    func updateUIViewController(_ controller: SFSafariViewController, context: Context) {}
}
