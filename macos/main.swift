// portdeck app: runs portdeck.py in the background.
// Dock icon + window = full page. Menu bar popover = running servers only.
// Build: ./macos/build.sh
import Cocoa
import ServiceManagement
import WebKit

let port = 7979
let pageURL = URL(string: "http://127.0.0.1:\(port)/")!
let compactURL = URL(string: "http://127.0.0.1:\(port)/?compact=1")!

final class App: NSObject, NSApplicationDelegate, WKUIDelegate, WKScriptMessageHandler {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    let popover = NSPopover()
    var popWeb: WKWebView!
    var winWeb: WKWebView!
    var window: NSWindow!
    var backend: Process?

    func applicationDidFinishLaunching(_ note: Notification) {
        startBackend()
        NSApp.applicationIconImage = makeIcon()
        NSApp.mainMenu = makeMenu()

        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "portdeck")  // popover's "Open window" button
        popWeb = WKWebView(frame: NSRect(x: 0, y: 0, width: 460, height: 520), configuration: config)
        winWeb = WKWebView(frame: NSRect(x: 0, y: 0, width: 960, height: 760), configuration: config)
        popWeb.uiDelegate = self
        winWeb.uiDelegate = self

        let vc = NSViewController()
        vc.view = popWeb
        popover.contentViewController = vc
        popover.contentSize = popWeb.frame.size
        popover.behavior = .transient

        window = NSWindow(contentRect: winWeb.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "portdeck"
        window.contentView = winWeb
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("portdeck")

        if let button = item.button {
            button.image = NSImage(systemSymbolName: "server.rack", accessibilityDescription: "portdeck")
            button.target = self
            button.action = #selector(clicked)
            button.sendAction(on: [.leftMouseUp, .rightMouseUp])
        }
        load(attempt: 0)
        showWindow()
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
                    self.popWeb.load(URLRequest(url: compactURL))
                    self.winWeb.load(URLRequest(url: pageURL))
                } else if attempt < 50 {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { self.load(attempt: attempt + 1) }
                } else {
                    let msg = "<p style='font:14px -apple-system;padding:20px'>portdeck could not start. "
                        + "Is python3 installed? Try <code>xcode-select --install</code>.</p>"
                    self.popWeb.loadHTMLString(msg, baseURL: nil)
                    self.winWeb.loadHTMLString(msg, baseURL: nil)
                }
            }
        }.resume()
    }

    @objc func showWindow() {
        popover.performClose(nil)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func clicked() {
        if NSApp.currentEvent?.type == .rightMouseUp { return showStatusMenu() }
        if popover.isShown {
            popover.performClose(nil)
        } else if let button = item.button {
            popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    func showStatusMenu() {
        let menu = NSMenu()
        menu.addItem(withTitle: "Open Window", action: #selector(showWindow), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Open in Browser", action: #selector(openInBrowser), keyEquivalent: "").target = self
        let login = menu.addItem(withTitle: "Launch at Login", action: #selector(toggleLogin), keyEquivalent: "")
        login.target = self
        login.state = SMAppService.mainApp.status == .enabled ? .on : .off
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit portdeck (stops its servers)",
                     action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        item.menu = menu
        item.button?.performClick(nil)
        item.menu = nil
    }

    // App and Edit menus: Cmd+Q, and Cmd+C/V/X/A in the text fields.
    func makeMenu() -> NSMenu {
        let main = NSMenu()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Launch at Login", action: #selector(toggleLogin), keyEquivalent: "").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit portdeck", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        main.addItem(withTitle: "portdeck", action: nil, keyEquivalent: "").submenu = appMenu
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        main.addItem(withTitle: "Edit", action: nil, keyEquivalent: "").submenu = edit
        let win = NSMenu(title: "Window")
        win.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        win.addItem(withTitle: "Minimize", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        main.addItem(withTitle: "Window", action: nil, keyEquivalent: "").submenu = win
        return main
    }

    // Dock icon drawn from the same symbol as the menu bar icon.
    func makeIcon() -> NSImage {
        NSImage(size: NSSize(width: 512, height: 512), flipped: false) { rect in
            NSColor(calibratedRed: 0.09, green: 0.10, blue: 0.13, alpha: 1).setFill()
            NSBezierPath(roundedRect: rect.insetBy(dx: 40, dy: 40), xRadius: 90, yRadius: 90).fill()
            let cfg = NSImage.SymbolConfiguration(pointSize: 230, weight: .semibold)
                .applying(.init(paletteColors: [NSColor(calibratedRed: 0.48, green: 0.64, blue: 1, alpha: 1)]))
            if let sym = NSImage(systemSymbolName: "server.rack", accessibilityDescription: nil)?
                .withSymbolConfiguration(cfg) {
                let s = sym.size
                sym.draw(in: NSRect(x: (rect.width - s.width) / 2, y: (rect.height - s.height) / 2,
                                    width: s.width, height: s.height))
            }
            return true
        }
    }

    @objc func openInBrowser() { focusOrOpen(pageURL) }

    // If the site is already open in the default browser, bring that tab to the front; else open it.
    // Chrome-family and Safari can be scripted; other browsers just get a new tab.
    func focusOrOpen(_ url: URL) {
        let isLocal = url.host == "localhost" || url.host == "127.0.0.1"
        guard isLocal, let port = url.port,
              let browser = NSWorkspace.shared.urlForApplication(toOpen: URL(string: "http://example.com")!),
              let id = Bundle(url: browser)?.bundleIdentifier else {
            NSWorkspace.shared.open(url)
            return
        }
        let match = "(u is \"http://localhost:\(port)\" or u starts with \"http://localhost:\(port)/\" "
            + "or u is \"http://127.0.0.1:\(port)\" or u starts with \"http://127.0.0.1:\(port)/\")"
        let safari = id == "com.apple.Safari"
        let pickTab = safari ? "set current tab of w to t" : "set active tab index of w to i"
        let script = """
            tell application id "\(id)"
              if it is not running then return false
              repeat with w in windows
                set i to 0
                repeat with t in tabs of w
                  set i to i + 1
                  try
                    set u to URL of t
                    if \(match) then
                      \(pickTab)
                      set index of w to 1
                      activate
                      return true
                    end if
                  end try
                end repeat
              end repeat
            end tell
            return false
            """
        let chromeLike = ["com.google.Chrome", "com.naver.Whale", "com.microsoft.edgemac", "com.brave.Browser"]
        if safari || chromeLike.contains(id) {
            var err: NSDictionary?
            if NSAppleScript(source: script)?.executeAndReturnError(&err).booleanValue == true { return }
        }
        NSWorkspace.shared.open(url)
    }

    @objc func toggleLogin() {
        let service = SMAppService.mainApp
        do {
            if service.status == .enabled { try service.unregister() } else { try service.register() }
        } catch {
            NSAlert(error: error).runModal()
        }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.body as? String == "open" { showWindow() }
        // a server just started: open its site, but only ever a local one
        if let body = message.body as? [String: Any], let s = body["url"] as? String, let url = URL(string: s),
           url.scheme == "http", url.host == "localhost" || url.host == "127.0.0.1" {
            focusOrOpen(url)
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
        if let url = navigationAction.request.url { focusOrOpen(url) }
        return nil
    }

    // Clicking the Dock icon brings the window back.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return true
    }

    // Closing the window keeps portdeck in the menu bar; Cmd+Q quits.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationWillTerminate(_ note: Notification) {
        backend?.terminate()  // SIGTERM: portdeck stops the servers it started
        backend?.waitUntilExit()
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)  // Dock icon + menu bar icon
app.run()
