// portdeck menu bar app: runs portdeck.py in the background and shows its page in a popover.
// Build: ./macos/build.sh
import Cocoa
import ServiceManagement
import WebKit

let port = 7979
let pageURL = URL(string: "http://127.0.0.1:\(port)/")!

final class App: NSObject, NSApplicationDelegate, WKUIDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    let popover = NSPopover()
    let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 520, height: 640))
    var backend: Process?

    func applicationDidFinishLaunching(_ note: Notification) {
        startBackend()
        web.uiDelegate = self
        let vc = NSViewController()
        vc.view = web
        popover.contentViewController = vc
        popover.contentSize = web.frame.size
        popover.behavior = .transient
        if let button = item.button {
            button.image = NSImage(systemSymbolName: "server.rack", accessibilityDescription: "portdeck")
            button.target = self
            button.action = #selector(clicked)
            button.sendAction(on: [.leftMouseUp, .rightMouseUp])
        }
        load(attempt: 0)
    }

    func startBackend() {
        guard let script = Bundle.main.path(forResource: "portdeck", ofType: "py") else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = [script, "--no-browser", "--port", String(port)]
        do { try p.run(); backend = p } catch { NSLog("portdeck: backend failed: \(error)") }
    }

    // The backend needs a moment to open its port; retry for ~10 s.
    func load(attempt: Int) {
        var req = URLRequest(url: pageURL)
        req.timeoutInterval = 1
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            DispatchQueue.main.async {
                if resp != nil {
                    self.web.load(URLRequest(url: pageURL))
                } else if attempt < 50 {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { self.load(attempt: attempt + 1) }
                } else {
                    self.web.loadHTMLString(
                        "<p style='font:14px -apple-system;padding:20px'>portdeck could not start. "
                            + "Is python3 installed? Try <code>xcode-select --install</code>.</p>", baseURL: nil)
                }
            }
        }.resume()
    }

    @objc func clicked() {
        if NSApp.currentEvent?.type == .rightMouseUp { return showMenu() }
        if popover.isShown {
            popover.performClose(nil)
        } else if let button = item.button {
            popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    func showMenu() {
        let menu = NSMenu()
        menu.addItem(withTitle: "Open in Browser", action: #selector(openInBrowser), keyEquivalent: "").target = self
        let login = menu.addItem(withTitle: "Launch at Login", action: #selector(toggleLogin), keyEquivalent: "")
        login.target = self
        login.state = SMAppService.mainApp.status == .enabled ? .on : .off
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit portdeck (stops its servers)",
                     action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.menu = menu
        item.button?.performClick(nil)
        item.menu = nil
    }

    @objc func openInBrowser() { NSWorkspace.shared.open(pageURL) }

    @objc func toggleLogin() {
        let service = SMAppService.mainApp
        do {
            if service.status == .enabled { try service.unregister() } else { try service.register() }
        } catch {
            NSAlert(error: error).runModal()
        }
    }

    // The page uses confirm() before deleting or stopping; WKWebView shows nothing without this.
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    // localhost:<port> links open in the default browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    func applicationWillTerminate(_ note: Notification) {
        backend?.terminate()  // SIGTERM: portdeck stops the servers it started
        backend?.waitUntilExit()
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)  // menu bar only, no Dock icon
app.run()
