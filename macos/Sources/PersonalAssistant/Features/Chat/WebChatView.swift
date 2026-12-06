import AppKit
import SwiftUI
import WebKit

/// A page of the React web app (web/, OpenUI) served by the backend at /app, in a web view: the AI Assistant chat
/// by default, or another page (`page`: "goals", "dashboards"…, which the web app reads from the address's #).
/// The token is handed over in a script before the page loads (never in the URL); the web view keeps nothing on
/// disk; links to other sites open in the default browser.
struct WebChatView: View {
    var page: String? = nil
    var title = "AI Assistant"
    /// Buttons on the page can switch the Mac app to one of its own pages (sudoai://open/<page> in the web app).
    var openSection: ((SidebarItem) -> Void)? = nil
    @Environment(\.api) private var api
    @State private var phase: Phase = .loading
    @State private var reloadID = 0

    enum Phase: Equatable { case loading, ready, failed(String) }

    var body: some View {
        if let api {
            ZStack {
                WebAppView(api: api, path: "app/", fragment: page.map { "/\($0)" }, reloadID: reloadID,
                           openSection: openSection) { phase = $0 }
                    .opacity(phase == .ready ? 1 : 0)
                switch phase {
                case .loading:
                    LoadingState(text: page == nil ? "Opening the chat…" : "Opening \(title)…")
                case .failed(let detail):
                    EmptyState(icon: "exclamationmark.bubble", title: page == nil ? "Couldn’t open the chat" : "Couldn’t open \(title)",
                               message: "Quit and reopen sudoAI. If it keeps happening, rebuild the app with "
                                   + "scripts/build_app.sh. (\(detail))",
                               actionTitle: "Try Again") { phase = .loading; reloadID += 1 }
                case .ready:
                    EmptyView()
                }
            }
            .navigationTitle(title)
            .id(page)  // a different page gets its own web view
        } else {
            LoadingState(text: "Starting…")
        }
    }
}

private struct WebAppView: NSViewRepresentable {
    let api: APIClient
    let path: String
    var fragment: String? = nil
    let reloadID: Int
    var openSection: ((SidebarItem) -> Void)? = nil
    let onPhase: (WebChatView.Phase) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(origin: api.baseURL, onPhase: onPhase) }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()  // nothing about the chats is written by the web view
        config.userContentController.addUserScript(WKUserScript(source: api.webAppTokenScript,
                                                                injectionTime: .atDocumentStart,
                                                                forMainFrameOnly: true))
        // The page asks to show one of the app's own pages: {open: "schedule"} (a known sidebar item only).
        config.userContentController.add(context.coordinator, name: "sudoai")
        context.coordinator.openSection = openSection
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.setValue(false, forKey: "drawsBackground")  // no white flash before the page paints
        context.coordinator.reloadID = reloadID
        web.load(URLRequest(url: url))
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        context.coordinator.onPhase = onPhase
        context.coordinator.openSection = openSection
        if context.coordinator.reloadID != reloadID {
            context.coordinator.reloadID = reloadID
            web.load(URLRequest(url: url))
        }
    }

    private var url: URL {
        var c = URLComponents(url: api.baseURL.appending(path: path), resolvingAgainstBaseURL: false)!
        c.fragment = fragment
        return c.url!
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        let origin: URL
        var onPhase: (WebChatView.Phase) -> Void
        var openSection: ((SidebarItem) -> Void)?
        var reloadID = 0

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard isOwn(message.frameInfo.request.url), let body = message.body as? [String: Any],
                  let name = body["open"] as? String, let item = SidebarItem(rawValue: name) else { return }
            openSection?(item)
        }

        init(origin: URL, onPhase: @escaping (WebChatView.Phase) -> Void) {
            self.origin = origin
            self.onPhase = onPhase
        }

        private func isOwn(_ url: URL?) -> Bool {
            url?.host == origin.host && url?.port == origin.port && url?.scheme == origin.scheme
        }

        /// Only the app's own pages load here; any other link opens in the default browser.
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
            if isOwn(action.request.url) || action.request.url?.scheme == "about" {
                decisionHandler(.allow)
            } else {
                if let url = action.request.url, ["http", "https", "mailto"].contains(url.scheme ?? "") {
                    NSWorkspace.shared.open(url)
                }
                decisionHandler(.cancel)
            }
        }

        /// The built page isn't there (404): say so instead of showing the backend's error text.
        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
            if let http = response.response as? HTTPURLResponse, http.statusCode >= 400, response.isForMainFrame {
                decisionHandler(.cancel)
                onPhase(.failed(http.statusCode == 404 ? "the web app isn’t built" : "error \(http.statusCode)"))
            } else {
                decisionHandler(.allow)
            }
        }

        /// window.open / target=_blank: open in the default browser.
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = action.request.url, ["http", "https", "mailto"].contains(url.scheme ?? "") {
                NSWorkspace.shared.open(url)
            }
            return nil
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { onPhase(.ready) }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            onPhase(.failed(error.localizedDescription))
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code == NSURLErrorCancelled { return }  // our own cancel above, or a reload
            onPhase(.failed(error.localizedDescription))
        }
    }
}
