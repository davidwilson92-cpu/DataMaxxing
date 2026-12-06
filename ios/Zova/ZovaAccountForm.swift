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

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let pendingLink {
                Text("Connect Apple to your Zova account").font(.headline)
                Text("Enter your existing Zova password once to link this Apple sign-in.").font(.callout)
                SecureField("Zova password", text: $linkPassword).textContentType(.password)
                    .textFieldStyle(.roundedBorder)
                Button("Link Apple and sign in") {
                    let password = linkPassword
                    linkPassword = ""
                    Task { await finish(pendingLink, consent: false, password: password) }
                }.buttonStyle(ZovaPrimary()).disabled(linkPassword.isEmpty || session.working)
                Button("Cancel") {
                    self.pendingLink = nil; linkPassword = ""; problem = nil; attempt += 1
                }.disabled(session.working)
            } else if let pendingSignup {
                Text("Create your Zova account").font(.headline)
                Text("To finish signing up with Apple, accept the Terms of Service and Privacy Policy.").font(.callout)
                HStack {
                    Link("Terms of Service", destination: session.configuration.base.appendingPathComponent("terms-of-service"))
                    Spacer()
                    Link("Privacy Policy", destination: session.configuration.base.appendingPathComponent("privacy-policy"))
                }.font(.footnote)
                Button("Agree and continue") {
                    Task { await finish(pendingSignup, consent: true) }
                }.buttonStyle(ZovaPrimary()).disabled(session.working)
                Button("Cancel") { self.pendingSignup = nil; attempt += 1 }.disabled(session.working)
            } else {
                SignInWithAppleButton(.continue) { request in
                    request.requestedScopes = [.email]
                    request.nonce = nonce
                } onCompletion: { result in
                    guard let challenge = nonce else { return }
                    nonce = nil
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
                    .disabled(nonce == nil || session.working)
            }
            if let problem {
                Text(problem).font(.callout).accessibilityAddTraits(.updatesFrequently)
                if nonce == nil && pendingSignup == nil && pendingLink == nil && !session.working {
                    Button("Retry Apple sign-in") { attempt += 1 }
                }
            }
        }.alert("Apple sign-in couldn’t finish", isPresented: $showingFailure) {
            Button("Sign in with email") { usePassword() }
            Button("Close", role: .cancel) {}
        } message: { Text(problem ?? "Please try again.") }
        .task(id: attempt) {
            guard pendingSignup == nil && pendingLink == nil else { return }
            do { nonce = try await session.api.appleChallenge() }
            catch { problem = error.localizedDescription }
        }
    }

    @MainActor private func finish(_ signup: PendingAppleSignup, consent: Bool, password: String? = nil) async {
        guard !session.working else { return }
        session.working = true; problem = nil
        defer { session.working = false }
        do {
            try await session.api.appleLogin(token: signup.token, nonce: signup.nonce, acceptsTerms: consent, linkPassword: password)
        } catch let link as AppleAccountLinkRequired {
            pendingSignup = nil; pendingLink = signup
            problem = password == nil ? nil : link.message
            return
        } catch ZovaFailure.server(let detail) where !consent && detail.hasPrefix("Choose Create an account") {
            // The server rolls back its challenge claim until the new account has consent.
            pendingSignup = signup
            return
        } catch {
            pendingSignup = nil; pendingLink = nil; problem = error.localizedDescription; showingFailure = true; attempt += 1
            return
        }
        pendingSignup = nil; pendingLink = nil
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
                        Toggle("I accept the terms and privacy policy", isOn: $terms).tint(ZovaDesign.purple)
                        HStack {
                            Button("Terms of Service") { policy = .terms }
                            Spacer()
                            Button("Privacy Policy") { policy = .privacy }
                        }.font(.footnote)
                        ZovaAppleButton(session: session, acceptsTerms: terms, usePassword: { returnToSignIn(email) }).disabled(!terms || working)
                        Text("Or use email").font(.headline)
                        TextField("Name", text: $name, prompt: Text("Name").foregroundColor(.white.opacity(0.72))).textContentType(.name)
                        TextField("Email address", text: $email, prompt: Text("Email address").foregroundColor(.white.opacity(0.72))).textContentType(.emailAddress)
                            .keyboardType(.emailAddress).textInputAutocapitalization(.never).autocorrectionDisabled()
                    }
                    switch screen {
                    case .signup, .reset:
                        SecureField("New password", text: $password, prompt: Text("New password").foregroundColor(.white.opacity(0.72))).textContentType(.newPassword)
                        SecureField("Confirm password", text: $confirmation, prompt: Text("Confirm password").foregroundColor(.white.opacity(0.72))).textContentType(.newPassword)
                        Text("Use 10–256 characters.")
                    default: EmptyView()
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
