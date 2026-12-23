import SwiftUI
import WebKit

/// The screens the user's own PC serves, the same ones the Android app shows. It opens that one address; every other
/// link goes to Safari.
struct PCView: UIViewRepresentable {
    let pairing: Pairing
    @Binding var opening: String
    @Binding var problem: String

    func makeCoordinator() -> Guide { Guide(self) }

    func makeUIView(context: Context) -> WKWebView {
        let how = WKWebViewConfiguration()
        how.allowsInlineMediaPlayback = true
        how.mediaTypesRequiringUserActionForPlayback = []      // the assistant answers out loud
        how.applicationNameForUserAgent = "TactwellApp/\(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0")"
        let web = WKWebView(frame: .zero, configuration: how)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.isOpaque = false
        web.scrollView.contentInsetAdjustmentBehavior = .never
        context.coordinator.show(web)
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {
        let moved = context.coordinator.view.pairing != pairing
        let retry = context.coordinator.failed && problem.isEmpty
        context.coordinator.view = self
        if moved || retry || !opening.isEmpty { context.coordinator.show(web) }
    }

    final class Guide: NSObject, WKNavigationDelegate, WKUIDelegate {
        var view: PCView
        var failed = false

        init(_ view: PCView) { self.view = view }

        func show(_ web: WKWebView) {
            failed = false
            var to = URLComponents(url: view.pairing.url, resolvingAgainstBaseURL: false)!
            to.path = "/"
            var ask: [URLQueryItem] = []
            if view.opening == "talk" { ask.append(URLQueryItem(name: "talk", value: nil)) }
            // the first time, the page gets the key; it takes it out of the address at once and keeps it itself
            if !UserDefaults.standard.bool(forKey: "handed") { ask.append(URLQueryItem(name: "token", value: view.pairing.key)) }
            to.queryItems = ask.isEmpty ? nil : ask
            // a "+" in a key would be read as a space
            to.percentEncodedQuery = to.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
            web.load(URLRequest(url: to.url!, timeoutInterval: 20))
            if !view.opening.isEmpty { DispatchQueue.main.async { self.view.opening = "" } }
        }

        func webView(_ web: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            guard let to = action.request.url else { return .cancel }
            if view.pairing.holds(to) || ["about", "blob"].contains(to.scheme ?? "") { return .allow }
            if action.navigationType == .linkActivated, ["https", "http", "mailto", "tel"].contains(to.scheme ?? "") {
                await UIApplication.shared.open(to)
            }
            return .cancel
        }

        func webView(_ web: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
            guard response.isForMainFrame, let code = (response.response as? HTTPURLResponse)?.statusCode, code >= 500 else { return .allow }
            fail("The PC answers, but the assistant isn't running on it.")     // Tailscale's own error page, not ours
            return .cancel
        }

        private func fail(_ why: String) {
            failed = true
            view.problem = why
        }

        func webView(_ web: WKWebView, didFinish navigation: WKNavigation!) {
            UserDefaults.standard.set(true, forKey: "handed")
        }

        func webView(_ web: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            let e = error as NSError
            // a newer page took over, or this app itself said no to a link: neither is trouble
            if e.code == NSURLErrorCancelled || (e.domain == "WebKitErrorDomain" && e.code == 102) { return }
            fail("Is it on, and does this iPhone have Tailscale on?")
        }

        func webViewWebContentProcessDidTerminate(_ web: WKWebView) { web.reload() }    // iOS took its memory while away

        /// The microphone, for the user's own PC's page and nobody else. iOS still asks the person first.
        func webView(_ web: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo,
                     type: WKMediaCaptureType, decisionHandler: @escaping @MainActor (WKPermissionDecision) -> Void) {
            let page = view.pairing.url
            let ours = type == .microphone && frame.isMainFrame && origin.protocol == "https" && origin.host == page.host
                && (origin.port == 0 ? 443 : origin.port) == (page.port ?? 443)
            decisionHandler(ours ? .grant : .deny)
        }
    }
}
