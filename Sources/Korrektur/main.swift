// Korrektur: a Mac app around server/korrektur.py. It runs one local server (the hub) for all
// papers; each window shows one paper. With "Share on Local Network" on, the
// same pages are served to other devices (iPhone, iPad, another computer) that
// have the link with the access key. Files and computing stay on this Mac.
import Cocoa
import CoreImage.CIFilterBuiltins
import WebKit

let appName = "Korrektur"
let hubPort = 8765

// MARK: - finding the tools

/// GUI apps start with a minimal PATH; add the usual Homebrew and TeX places.
func toolPATH() -> String {
    let home = NSHomeDirectory()
    let extra = ["/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin",
                 home + "/Library/TinyTeX/bin/universal-darwin", "/Library/TeX/texbin",
                 "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    let cur = ProcessInfo.processInfo.environment["PATH"] ?? ""
    return (extra + cur.split(separator: ":").map(String.init)).reduce(into: [String]()) {
        if !$0.contains($1) { $0.append($1) }
    }.joined(separator: ":")
}

func findTool(_ name: String) -> String? {
    for dir in toolPATH().split(separator: ":") {
        let p = "\(dir)/\(name)"
        if FileManager.default.isExecutableFile(atPath: p) { return p }
    }
    return nil
}

// MARK: - settings shared with the server (and the background service)

let supportDir = NSHomeDirectory() + "/Library/Application Support/Korrektur"
let agentPlist = NSHomeDirectory() + "/Library/LaunchAgents/local.korrektur.server.plist"
let serviceLog = NSHomeDirectory() + "/Library/Logs/Korrektur.log"

enum Settings {
    static func read() -> [String: Any] {
        guard let d = FileManager.default.contents(atPath: supportDir + "/settings.json"),
              let v = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return [:] }
        return v
    }
    static var lan: Bool { (read()["lan"] as? Bool) ?? false }
    static var keepAwake: Bool { (read()["keepAwake"] as? Bool) ?? true }
}

// MARK: - the hub: one korrektur.py server for every paper

/// Either a server this app starts and stops (its child), or the background
/// service (a launchd agent) that keeps running after the app quits.
final class Hub {
    var proc: Process?
    var stdinPipe = Pipe()
    var log = ""
    var base: URL?                 // http://127.0.0.1:port/
    var lanLinks: [String] = []    // http://name.local:port/?k=…, http://192.168…:port/?k=…
    var lan = false
    var keepAwake = false          // the server is keeping the Mac awake (on power)
    var pid: Int?
    var error: String?
    var waiting: [() -> Void] = []
    var onChange: (() -> Void)?
    private var expectingExit = false

    /// The background service is installed (it starts at login and outlives the app).
    var service: Bool { FileManager.default.fileExists(atPath: agentPlist) }
    var script: String { Bundle.main.resourcePath! + "/server/korrektur.py" }

    func start() {
        base = nil; lanLinks = []; error = nil; pid = nil
        guard let py = findTool("python3") else { return fail("python3 was not found. Install it with Homebrew: brew install python") }
        if findTool("pandoc") == nil { return fail("pandoc was not found. Install it with Homebrew: brew install pandoc") }
        if service { return attach() }
        log = ""
        lan = Settings.lan
        let p = Process()
        p.executableURL = URL(fileURLWithPath: py)
        p.arguments = ["-u", script, "--port", String(hubPort), "--no-open", "--watch-stdin", "--use-settings"]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = toolPATH()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
        let out = Pipe()
        stdinPipe = Pipe()
        p.standardOutput = out
        p.standardError = out
        p.standardInput = stdinPipe
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard !d.isEmpty, let s = String(data: d, encoding: .utf8) else { return }
            DispatchQueue.main.async { self?.received(s) }
        }
        expectingExit = false
        p.terminationHandler = { [weak self] pr in
            DispatchQueue.main.async {
                guard let self = self, !self.expectingExit else { return }
                self.fail("The Korrektur server stopped (exit \(pr.terminationStatus)).\n\n" + self.log)
            }
        }
        do { try p.run(); proc = p } catch { fail("Could not start the server: \(error.localizedDescription)") }
    }

    /// Use the background service: ask it how it runs (and wait for it after login or a restart).
    func attach(notPid: Int? = nil, tries: Int = 60) {
        var req = URLRequest(url: URL(string: "http://127.0.0.1:\(hubPort)/api/hub")!)
        req.timeoutInterval = 1
        URLSession.shared.dataTask(with: req) { [weak self] data, _, _ in
            let h = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            DispatchQueue.main.async { self?.attached(h, notPid: notPid, tries: tries) }
        }.resume()
    }

    private func attached(_ h: [String: Any]?, notPid: Int?, tries: Int) {
        if let h = h, (h["service"] as? Bool) == true, (h["pid"] as? Int) != notPid {
            base = URL(string: "http://127.0.0.1:\(hubPort)/")
            lan = (h["lan"] as? Bool) ?? false
            lanLinks = (h["links"] as? [String]) ?? []
            keepAwake = (h["keepAwake"] as? Bool) ?? false
            pid = h["pid"] as? Int
            let w = waiting; waiting = []; w.forEach { $0() }
            onChange?()
            return
        }
        if tries <= 0 {
            return fail("The background Korrektur server does not answer on port \(hubPort).\n"
                        + "Turn off File › Keep Running in the Background to use the app on its own.\n\n" + serviceLogTail())
        }
        // not up after a few seconds: (re)load the agent once
        if tries == 48 { tool(["service", "install"]) { _, _ in } }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in self?.attach(notPid: notPid, tries: tries - 1) }
    }

    func serviceLogTail() -> String {
        guard let s = try? String(contentsOfFile: serviceLog, encoding: .utf8) else { return "(no log at \(serviceLog))" }
        return String(s.suffix(20000))
    }

    /// Runs `python3 korrektur.py <args>` off the main thread.
    func tool(_ args: [String], done: @escaping (Int32, String) -> Void) {
        guard let py = findTool("python3") else { return done(127, "python3 not found") }
        let script = self.script
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: py)
            p.arguments = [script] + args
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = toolPATH()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            p.environment = env
            let out = Pipe()
            p.standardOutput = out
            p.standardError = out
            var rc: Int32 = 1
            var text = ""
            do {
                try p.run()
                let d = out.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                rc = p.terminationStatus
                text = String(data: d, encoding: .utf8) ?? ""
            } catch { text = error.localizedDescription }
            DispatchQueue.main.async { done(rc, text) }
        }
    }

    func received(_ s: String) {
        log += s
        if log.count > 300_000 { log = String(log.suffix(150_000)) }
        var changed = false
        for line in s.split(separator: "\n") {
            if line.hasPrefix("KORREKTUR_URL "), base == nil {
                base = URL(string: String(line.dropFirst(10)).trimmingCharacters(in: .whitespaces)); changed = true
            } else if line.hasPrefix("KORREKTUR_LAN ") {
                lanLinks.append(String(line.dropFirst(10)).trimmingCharacters(in: .whitespaces)); changed = true
            }
        }
        if base != nil && !waiting.isEmpty { let w = waiting; waiting = []; w.forEach { $0() } }
        if changed { onChange?() }
    }

    func fail(_ msg: String) { error = msg; let w = waiting; waiting = []; w.forEach { $0() }; onChange?() }

    /// Run `f` once the server is up (or has failed).
    func whenReady(_ f: @escaping () -> Void) { if base != nil || error != nil { f() } else { waiting.append(f) } }

    /// Stops the app's own server; the background service keeps running.
    func stop() {
        expectingExit = true
        try? stdinPipe.fileHandleForWriting.close()   // the server exits when its stdin closes
        if let p = proc, p.isRunning { p.terminate(); p.waitUntilExit() }
        proc = nil
    }

    /// Change sharing / keep-awake / the key (settings.json), then restart whichever server runs.
    func configure(_ args: [String], done: @escaping () -> Void) {
        let svc = service
        let old = pid
        if !svc { stop() }
        base = nil; lanLinks = []; error = nil
        onChange?()
        tool(["service", "set"] + args) { [weak self] _, _ in
            guard let self = self else { return }
            if svc { self.attach(notPid: old) } else { self.start() }
            done()
        }
    }

    /// Install or remove the background service; the app's own server makes way for it.
    func setService(_ on: Bool, done: @escaping (String?) -> Void) {
        if on {
            stop()
            base = nil; lanLinks = []; error = nil
            tool(["service", "set", "--lan", "on"]) { [weak self] _, _ in
                self?.tool(["service", "install"]) { rc, out in
                    guard let self = self else { return }
                    if rc != 0 { self.start(); return done(out) }
                    self.attach(); done(nil)
                }
            }
        } else {
            base = nil; lanLinks = []; error = nil
            tool(["service", "uninstall"]) { [weak self] _, _ in self?.start(); done(nil) }
        }
    }

    var running: Bool { service || proc?.isRunning == true }
}

// MARK: - one window per .tex file

/// A web view whose empty toolbar area drags the window (the windows have no title bar).
/// The page reports where its toolbar is and where its buttons are.
final class DragWebView: WKWebView {
    var dragRects: [CGRect] = []
    var holes: [CGRect] = []
    override func mouseDown(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        let z = pageZoom
        let pt = CGPoint(x: p.x / z, y: (isFlipped ? p.y : bounds.height - p.y) / z)
        if dragRects.contains(where: { $0.contains(pt) }) && !holes.contains(where: { $0.contains(pt) }) {
            if event.clickCount == 2 { window?.performZoom(nil); return }
            window?.performDrag(with: event)
            return
        }
        super.mouseDown(with: event)
    }
}

/// Passes page messages on without keeping the window alive.
final class WeakHandler: NSObject, WKScriptMessageHandler {
    weak var target: PaperWindow?
    init(_ t: PaperWindow) { target = t }
    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) { target?.message(m.body) }
}

/// One window: the start page (explorer) or a paper.
final class PaperWindow: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {
    enum Start { case home(folder: URL?), file(URL) }
    var start: Start
    var file: URL?                 // the paper shown now, if any
    let window: NSWindow
    let web: DragWebView
    let hub: Hub
    var loaded = false
    var onClose: ((PaperWindow) -> Void)?
    var onMessage: ((PaperWindow, [String: Any]) -> Void)?
    var closingConfirmed = false
    private var titleObs: NSKeyValueObservation?

    init(_ start: Start, hub: Hub) {
        self.start = start
        self.hub = hub
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .default()          // keeps unsaved edits between launches
        web = DragWebView(frame: .zero, configuration: cfg)
        if #available(macOS 13.3, *) { web.isInspectable = true }
        let frame = NSScreen.main.map { s -> NSRect in
            let v = s.visibleFrame
            let w = min(1100, v.width - 80), h = v.height - 60
            return NSRect(x: v.midX - w / 2, y: v.minY + 30, width: w, height: h)
        } ?? NSRect(x: 100, y: 100, width: 1100, height: 800)
        window = NSWindow(contentRect: frame,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        super.init()
        cfg.userContentController.add(WeakHandler(self), name: "korrektur")
        // no title bar: the page runs to the top edge, the window buttons sit over its toolbar
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        hideWindowButtons()
        window.backgroundColor = NSColor(name: nil) { a in
            a.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? NSColor(srgbRed: 0.106, green: 0.102, blue: 0.094, alpha: 1)
                                                                 : NSColor(srgbRed: 0.984, green: 0.98, blue: 0.969, alpha: 1)
        }
        window.title = "Korrektur"
        window.contentView = web
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.setFrameAutosaveName("KorrekturWindow")
        web.navigationDelegate = self
        web.uiDelegate = self
        titleObs = web.observe(\.title, options: [.new]) { [weak self] w, _ in
            if let t = w.title, !t.isEmpty { self?.window.title = t }
        }
        if case .file(let f) = start { file = f }
        showMessage("Starting Korrektur…", detail: "")
        window.makeKeyAndOrderFront(nil)
        load()
    }

    func url(for s: Start) -> URL? {
        guard let b = hub.base else { return nil }
        var c: URLComponents
        switch s {
        case .home(let folder):
            c = URLComponents(url: b, resolvingAgainstBaseURL: false)!
            c.queryItems = [URLQueryItem(name: "app", value: "1")] + (folder.map { [URLQueryItem(name: "folder", value: $0.path)] } ?? [])
        case .file(let f):
            c = URLComponents(url: b.appendingPathComponent("open"), resolvingAgainstBaseURL: false)!
            c.queryItems = [URLQueryItem(name: "path", value: f.path), URLQueryItem(name: "app", value: "1")]
        }
        return c.url
    }

    func go(_ s: Start) {
        start = s
        if case .file(let f) = s { file = f } else { file = nil }
        load()
    }

    func load() {
        hub.whenReady { [weak self] in
            guard let self = self else { return }
            if let e = self.hub.error { return self.showError("Korrektur could not start.", detail: e) }
            self.web.dragRects = []; self.web.holes = []
            if let u = self.url(for: self.start) { self.web.load(URLRequest(url: u)) }
        }
    }

    var showingPaper: Bool { web.url?.path.hasPrefix("/d/") == true }

    // MARK: messages from the page

    func message(_ body: Any) {
        guard let m = body as? [String: Any], let cmd = m["cmd"] as? String else { return }
        if cmd == "drag" {
            func rects(_ k: String) -> [CGRect] {
                ((m[k] as? [[Double]]) ?? []).compactMap { $0.count == 4 ? CGRect(x: $0[0], y: $0[1], width: $0[2], height: $0[3]) : nil }
            }
            web.dragRects = rects("drag"); web.holes = rects("holes")
            return
        }
        onMessage?(self, m)
    }

    // MARK: messages in the window

    func page(_ body: String) -> String {
        return """
        <!doctype html><meta charset="utf-8"><style>
        :root{color-scheme:light dark} body{font:14px -apple-system,system-ui;margin:0;display:flex;align-items:center;justify-content:center;height:100vh;color:#333;background:#fbfaf7}
        @media (prefers-color-scheme:dark){body{color:#ddd;background:#1b1a18}}
        .b{max-width:44rem;padding:2rem} h1{font-size:18px;font-weight:600;margin:0 0 .6rem}
        pre{font:11.5px ui-monospace,Menlo,monospace;white-space:pre-wrap;max-height:55vh;overflow:auto;background:rgba(127,127,127,.12);padding:.8rem;border-radius:6px}
        .s{width:22px;height:22px;border:2.5px solid rgba(127,127,127,.3);border-top-color:#2d5b8a;border-radius:50%;animation:r 0.8s linear infinite;margin-bottom:1rem}
        @keyframes r{to{transform:rotate(360deg)}}
        </style><div class="b">\(body)</div>
        """
    }
    func esc(_ s: String) -> String { s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;") }
    func showMessage(_ t: String, detail: String) {
        web.dragRects = [CGRect(x: 0, y: 0, width: 4000, height: 40)]; web.holes = []
        web.loadHTMLString(page("<div class=s></div><h1>\(esc(t))</h1><div>\(esc(detail))</div>"), baseURL: nil)
    }
    func showError(_ t: String, detail: String) {
        web.dragRects = [CGRect(x: 0, y: 0, width: 4000, height: 40)]; web.holes = []
        web.loadHTMLString(page("<h1>\(esc(t))</h1><pre>\(esc(detail))</pre>"), baseURL: nil)
    }

    // MARK: web view

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = action.request.url, let host = u.host, host != "127.0.0.1" && host != "localhost",
           action.navigationType == .linkActivated {
            NSWorkspace.shared.open(u)          // external links go to the browser
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard webView.url?.host == "127.0.0.1" else { return }
        loaded = true
        // which paper is shown now (the start page can open one in this window)
        webView.evaluateJavaScript("(window.__korrektur && window.__korrektur.path) || ''") { [weak self] r, _ in
            guard let self = self else { return }
            if let p = r as? String, !p.isEmpty { self.file = URL(fileURLWithPath: p); self.onMessage?(self, ["cmd": "opened", "path": p]) }
            else { self.file = nil }
        }
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { retry() }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { retry() }
    func retry() {
        // the server may be restarting (sharing switched on or off): try again
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
            guard let self = self, !self.closingConfirmed else { return }
            if self.hub.error != nil { return self.load() }
            if self.hub.running { self.reload() }
        }
    }

    // MARK: closing: unsaved edits are kept by the page, but say so

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if closingConfirmed || !loaded || !showingPaper { return true }
        web.evaluateJavaScript("(function(){var p=document.querySelector('#pend');return p&&p.classList.contains('has')?p.title:'';})()") { [weak self] r, _ in
            guard let self = self else { return }
            let pending = (r as? String) ?? ""
            if pending.isEmpty { self.closingConfirmed = true; self.window.close(); return }
            let a = NSAlert()
            a.messageText = "\(pending) in \(self.file?.lastPathComponent ?? "this paper")"
            a.informativeText = "They are not in the .tex yet. If you close without saving, they are kept and come back when you open this file again."
            a.addButton(withTitle: "Save to .tex and Close")
            a.addButton(withTitle: "Close")
            a.addButton(withTitle: "Cancel")
            a.beginSheetModal(for: self.window) { resp in
                if resp == .alertFirstButtonReturn {
                    self.save()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { self.closingConfirmed = true; self.window.close() }
                } else if resp == .alertSecondButtonReturn {
                    self.closingConfirmed = true; self.window.close()
                }
            }
        }
        return false
    }

    /// No red/yellow/green buttons: ⌘W closes, ⌘M minimises, ⌃⌘F full screen.
    func hideWindowButtons() {
        for b in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] {
            window.standardWindowButton(b)?.isHidden = true
        }
    }
    // macOS shows the buttons again after some window changes
    func windowDidBecomeKey(_ notification: Notification) { hideWindowButtons() }
    func windowDidResize(_ notification: Notification) { hideWindowButtons() }
    func windowDidExitFullScreen(_ notification: Notification) { hideWindowButtons() }
    func windowDidEnterFullScreen(_ notification: Notification) { hideWindowButtons() }

    func windowWillClose(_ notification: Notification) {
        closingConfirmed = true
        web.configuration.userContentController.removeScriptMessageHandler(forName: "korrektur")
        onClose?(self)
    }

    func save() { web.evaluateJavaScript("document.querySelector('#save') && document.querySelector('#save').click()") }
    func reload() {
        if let u = web.url, u.host == "127.0.0.1" { web.load(URLRequest(url: u)) } else { load() }
    }
}

// MARK: - the link window for other devices

final class ShareWindow: NSObject, NSWindowDelegate {
    let window: NSWindow
    let hub: Hub
    let qr = NSImageView()
    let link = NSTextField(labelWithString: "")
    let other = NSTextField(labelWithString: "")
    let note = NSTextField(wrappingLabelWithString: "")
    var onNewKey: (() -> Void)?

    init(hub: Hub) {
        self.hub = hub
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 440, height: 560), styleMask: [.titled, .closable],
                          backing: .buffered, defer: false)
        super.init()
        window.title = "Open Korrektur on Another Device"
        window.isReleasedWhenClosed = false
        window.delegate = self
        let v = NSStackView()
        v.orientation = .vertical
        v.alignment = .centerX
        v.spacing = 12
        v.edgeInsets = NSEdgeInsets(top: 20, left: 24, bottom: 20, right: 24)
        let title = NSTextField(wrappingLabelWithString: "Scan with the iPhone or iPad camera, or open the link in a browser on a computer on the same network.")
        title.alignment = .center
        qr.imageScaling = .scaleProportionallyUpOrDown
        qr.widthAnchor.constraint(equalToConstant: 260).isActive = true
        qr.heightAnchor.constraint(equalToConstant: 260).isActive = true
        link.isSelectable = true
        link.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        link.lineBreakMode = .byCharWrapping
        link.maximumNumberOfLines = 3
        other.isSelectable = true
        other.font = .monospacedSystemFont(ofSize: 10, weight: .regular)
        other.textColor = .secondaryLabelColor
        other.lineBreakMode = .byCharWrapping
        other.maximumNumberOfLines = 5
        note.textColor = .secondaryLabelColor
        note.font = .systemFont(ofSize: 11)
        note.alignment = .center
        note.stringValue = "Anyone with this link on your network can read and edit the .tex papers in your home folder. The device remembers it after the first visit. On iPhone or iPad, Share › Add to Home Screen gives Korrektur its own icon. “New Link” makes the old link stop working."
        let copy = NSButton(title: "Copy Link", target: self, action: #selector(copyLink))
        copy.keyEquivalent = "\r"
        let renew = NSButton(title: "New Link", target: self, action: #selector(newKey))
        let buttons = NSStackView(views: [renew, copy])
        buttons.spacing = 10
        [title, qr, link, other, buttons, note].forEach { v.addArrangedSubview($0) }
        [title, link, other, note].forEach { $0.widthAnchor.constraint(equalToConstant: 392).isActive = true }
        window.contentView = v
        refresh()
        window.center()
    }

    func refresh() {
        let links = hub.lanLinks
        guard let main = links.first else {
            link.stringValue = hub.base == nil || hub.lan ? "Starting…" : "Sharing is off."
            other.stringValue = ""
            qr.image = nil
            return
        }
        link.stringValue = main
        var more = Array(links.dropFirst())
        if hub.service { more.append("Works while Korrektur is closed (background server is on).") }
        else { more.append("Works while Korrektur is open. File › Keep Running in the Background makes it work when it's closed.") }
        other.stringValue = more.joined(separator: "\n")
        qr.image = qrImage(main)
    }

    func qrImage(_ s: String) -> NSImage? {
        let f = CIFilter.qrCodeGenerator()
        f.message = Data(s.utf8)
        f.correctionLevel = "M"
        guard let out = f.outputImage?.transformed(by: CGAffineTransform(scaleX: 10, y: 10)) else { return nil }
        let rep = NSCIImageRep(ciImage: out)
        let img = NSImage(size: rep.size)
        img.addRepresentation(rep)
        return img
    }

    @objc func copyLink() {
        guard let s = hub.lanLinks.first else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s, forType: .string)
    }

    @objc func newKey() {
        let a = NSAlert()
        a.messageText = "Make a new link?"
        a.informativeText = "Devices that opened the old link will need the new one."
        a.addButton(withTitle: "New Link")
        a.addButton(withTitle: "Cancel")
        a.beginSheetModal(for: window) { r in if r == .alertFirstButtonReturn { self.onNewKey?() } }
    }
}

// MARK: - app

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuItemValidation {
    let hub = Hub()
    var windows: [PaperWindow] = []
    var share: ShareWindow?
    var recentMenu = NSMenu(title: "Open Recent")
    var launchedWithFile = false
    var sharing: Bool { Settings.lan }
    var busy = false    // a server restart is under way

    func applicationDidFinishLaunching(_ n: Notification) {
        Migration.fromTEdit()
        buildMenu()
        hub.onChange = { [weak self] in self?.share?.refresh() }
        if Migration.oldServiceInstalled && !hub.service {
            // the background server ran under the earlier name: install it under the new one
            hub.tool(["service", "install"]) { [weak self] _, _ in self?.hub.start() }
        } else {
            hub.start()
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
            if self.windows.isEmpty && !self.launchedWithFile { self.newWindow(nil) }
        }
    }

    func application(_ app: NSApplication, open urls: [URL]) { launchedWithFile = true; urls.forEach { self.open($0) } }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { newWindow(nil) }
        return true
    }

    /// With sharing on, the app keeps serving other devices after its last window closes.
    /// (With the background service, the server keeps running even after the app quits.)
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { false }

    func applicationWillTerminate(_ n: Notification) { hub.stop() }

    @discardableResult
    func makeWindow(_ start: PaperWindow.Start) -> PaperWindow {
        let w = PaperWindow(start, hub: hub)
        w.onClose = { [weak self] w in self?.windows.removeAll { $0 === w } }
        w.onMessage = { [weak self] w, m in self?.pageMessage(w, m) }
        windows.append(w)
        return w
    }

    /// Opens a paper like VS Code: in the window that shows the start page, else in a new window.
    func open(_ url: URL, in target: PaperWindow? = nil) {
        let u = url.standardizedFileURL.resolvingSymlinksInPath()
        if let w = windows.first(where: { $0.file == u }) { w.window.makeKeyAndOrderFront(nil); return }
        if let w = target ?? front, !w.showingPaper { w.go(.file(u)); w.window.makeKeyAndOrderFront(nil) }
        else { makeWindow(.file(u)) }
        addRecent(u)
    }

    @objc func newWindow(_ sender: Any?) { makeWindow(.home(folder: nil)) }

    @objc func goHome(_ sender: Any?) { if let w = front { w.go(.home(folder: nil)) } else { newWindow(nil) } }

    func pickFiles(for w: PaperWindow?) {
        let p = NSOpenPanel()
        p.title = "Open a LaTeX file"
        p.allowedContentTypes = [.init(filenameExtension: "tex")!]
        p.allowsMultipleSelection = true
        p.canChooseDirectories = false
        NSApp.activate(ignoringOtherApps: true)
        if p.runModal() == .OK {
            for (i, u) in p.urls.enumerated() { open(u, in: i == 0 ? w : nil) }
        }
    }

    func pickFolder(for w: PaperWindow?) {
        let p = NSOpenPanel()
        p.title = "Open a folder"
        p.canChooseDirectories = true
        p.canChooseFiles = false
        p.allowsMultipleSelection = false
        NSApp.activate(ignoringOtherApps: true)
        guard p.runModal() == .OK, let u = p.url else { return }
        if let w = w ?? front, !w.showingPaper { w.go(.home(folder: u)) } else { makeWindow(.home(folder: u)) }
    }

    @objc func openDocument(_ sender: Any?) { pickFiles(for: nil) }
    @objc func openFolder(_ sender: Any?) { pickFolder(for: nil) }

    func pageMessage(_ w: PaperWindow, _ m: [String: Any]) {
        switch m["cmd"] as? String {
        case "openFile": pickFiles(for: w)
        case "openFolder": pickFolder(for: w)
        case "opened": if let p = m["path"] as? String { addRecent(URL(fileURLWithPath: p)) }
        default: break
        }
    }

    // MARK: sharing

    /// Restart the server with changed settings, then reload the windows.
    func reconfigure(_ args: [String], then: (() -> Void)? = nil) {
        busy = true
        hub.configure(args) { [weak self] in
            guard let self = self else { return }
            self.hub.whenReady {
                self.busy = false
                self.windows.forEach { $0.reload() }
                self.share?.refresh()
                then?()
            }
        }
    }

    @objc func toggleSharing(_ s: Any?) {
        let on = !sharing
        if !on && hub.service {
            let a = NSAlert()
            a.messageText = "Stop sharing on the network?"
            a.informativeText = "The background server keeps running for this Mac only; your iPhone or iPad can't reach it until sharing is on again."
            a.addButton(withTitle: "Stop Sharing")
            a.addButton(withTitle: "Cancel")
            if a.runModal() != .alertFirstButtonReturn { return }
        }
        reconfigure(["--lan", on ? "on" : "off"]) { [weak self] in
            if on { self?.showShare(nil) } else { self?.share?.window.close() }
        }
        if !on { share?.window.close() }
    }

    @objc func toggleKeepAwake(_ s: Any?) {
        reconfigure(["--keep-awake", Settings.keepAwake ? "off" : "on"])
    }

    @objc func toggleService(_ s: Any?) {
        let on = !hub.service
        let a = NSAlert()
        if on {
            a.messageText = "Keep Korrektur running in the background?"
            a.informativeText = "The Korrektur server keeps running after you quit the app and starts again when you log in, so your iPhone, iPad or other computers can open your papers any time this Mac is awake. Sharing on the local network is turned on.\n\nmacOS may show a notification about a new background item; leave it allowed."
            a.addButton(withTitle: "Keep Running")
        } else {
            a.messageText = "Stop running Korrektur in the background?"
            a.informativeText = "Other devices can then use Korrektur only while the app is open."
            a.addButton(withTitle: "Stop")
        }
        a.addButton(withTitle: "Cancel")
        if a.runModal() != .alertFirstButtonReturn { return }
        busy = true
        hub.setService(on) { [weak self] err in
            guard let self = self else { return }
            self.hub.whenReady {
                self.busy = false
                self.windows.forEach { $0.reload() }
                self.share?.refresh()
                if let e = err {
                    let b = NSAlert()
                    b.messageText = "Could not start the background server"
                    b.informativeText = e
                    b.runModal()
                } else if on { self.showShare(nil) }
            }
        }
    }

    @objc func showShare(_ s: Any?) {
        if !sharing { return reconfigure(["--lan", "on"]) { [weak self] in self?.showShare(nil) } }
        if share == nil {
            share = ShareWindow(hub: hub)
            share?.onNewKey = { [weak self] in self?.reconfigure(["--new-key"]) }
        }
        share?.refresh()
        share?.window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    // MARK: recent files

    var recent: [String] {
        get { UserDefaults.standard.stringArray(forKey: "recent") ?? [] }
        set { UserDefaults.standard.set(Array(newValue.prefix(12)), forKey: "recent"); fillRecent() }
    }
    func addRecent(_ u: URL) { recent = [u.path] + recent.filter { $0 != u.path } }
    func fillRecent() {
        recentMenu.removeAllItems()
        for path in recent where FileManager.default.fileExists(atPath: path) {
            let it = NSMenuItem(title: (path as NSString).lastPathComponent, action: #selector(openRecent(_:)), keyEquivalent: "")
            it.representedObject = path
            it.toolTip = path
            it.image = NSWorkspace.shared.icon(forFile: path)
            it.image?.size = NSSize(width: 16, height: 16)
            recentMenu.addItem(it)
        }
        if recentMenu.items.isEmpty { recentMenu.addItem(withTitle: "No recent files", action: nil, keyEquivalent: "") }
        recentMenu.addItem(.separator())
        recentMenu.addItem(withTitle: "Clear Menu", action: #selector(clearRecent(_:)), keyEquivalent: "")
    }
    @objc func openRecent(_ s: NSMenuItem) { if let p = s.representedObject as? String { open(URL(fileURLWithPath: p)) } }
    @objc func clearRecent(_ s: Any?) { recent = [] }

    // MARK: actions on the front window

    var front: PaperWindow? { windows.first { $0.window.isKeyWindow } ?? windows.first { $0.window.isMainWindow } }
    @objc func saveTex(_ s: Any?) { front?.save() }
    @objc func reloadPage(_ s: Any?) { front?.reload() }
    @objc func openInBrowser(_ s: Any?) { if let u = front?.web.url { NSWorkspace.shared.open(u) } else if let b = hub.base { NSWorkspace.shared.open(b) } }
    @objc func revealTex(_ s: Any?) { if let f = front?.file { NSWorkspace.shared.activateFileViewerSelecting([f]) } }
    @objc func openInEditor(_ s: Any?) { if let f = front?.file { NSWorkspace.shared.open(f) } }
    @objc func showLog(_ s: Any?) {
        let a = NSAlert()
        a.messageText = "Server log"
        let tv = NSTextView(frame: NSRect(x: 0, y: 0, width: 560, height: 300))
        let text = hub.service ? hub.serviceLogTail() : hub.log
        a.informativeText = hub.service ? serviceLog : ""
        tv.string = text.isEmpty ? "(empty)" : text
        tv.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        tv.isEditable = false
        let sv = NSScrollView(frame: tv.frame)
        sv.documentView = tv
        sv.hasVerticalScroller = true
        a.accessoryView = sv
        if let w = front?.window { a.beginSheetModal(for: w) } else { a.runModal() }
    }
    @objc func zoomIn(_ s: Any?) { if let w = front?.web { w.pageZoom = min(2.0, w.pageZoom + 0.1) } }
    @objc func zoomOut(_ s: Any?) { if let w = front?.web { w.pageZoom = max(0.6, w.pageZoom - 0.1) } }
    @objc func zoomReset(_ s: Any?) { front?.web.pageZoom = 1.0 }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        switch item.action {
        case #selector(toggleSharing(_:)):
            item.state = sharing ? .on : .off
            return !busy
        case #selector(toggleService(_:)):
            item.state = hub.service ? .on : .off
            return !busy
        case #selector(toggleKeepAwake(_:)):
            item.state = Settings.keepAwake ? .on : .off
            return !busy && sharing
        case #selector(showShare(_:)):
            return !busy
        case #selector(saveTex(_:)), #selector(revealTex(_:)), #selector(openInEditor(_:)):
            return front?.file != nil
        case #selector(reloadPage(_:)), #selector(goHome(_:)), #selector(zoomIn(_:)), #selector(zoomOut(_:)), #selector(zoomReset(_:)):
            return front != nil
        default: return true
        }
    }

    // MARK: menu bar

    func buildMenu() {
        let main = NSMenu()
        func add(_ title: String, _ items: [NSMenuItem]) {
            let m = NSMenu(title: title)
            items.forEach(m.addItem)
            let top = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            top.submenu = m
            main.addItem(top)
        }
        func item(_ t: String, _ a: Selector?, _ k: String = "", _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = NSMenuItem(title: t, action: a, keyEquivalent: k)
            i.keyEquivalentModifierMask = mods
            return i
        }
        add(appName, [
            item("About \(appName)", #selector(NSApplication.orderFrontStandardAboutPanel(_:))),
            .separator(),
            item("Hide \(appName)", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:))),
            .separator(),
            item("Quit \(appName)", #selector(NSApplication.terminate(_:)), "q"),
        ])
        let recentItem = item("Open Recent", nil)
        recentItem.submenu = recentMenu
        fillRecent()
        add("File", [
            item("New Window", #selector(newWindow(_:)), "n"),
            item("Open…", #selector(openDocument(_:)), "o"),
            item("Open Folder…", #selector(openFolder(_:)), "o", [.command, .shift]),
            recentItem,
            item("Start Page", #selector(goHome(_:)), "h", [.command, .shift]),
            .separator(),
            item("Save to .tex", #selector(saveTex(_:)), "s"),
            .separator(),
            item("Share on Local Network", #selector(toggleSharing(_:))),
            item("Show Link for Other Devices…", #selector(showShare(_:)), "k", [.command, .shift]),
            item("Keep Running in the Background", #selector(toggleService(_:))),
            item("Keep Mac Awake While Sharing (on Power)", #selector(toggleKeepAwake(_:))),
            .separator(),
            item("Open .tex in Editor", #selector(openInEditor(_:)), "e"),
            item("Show .tex in Finder", #selector(revealTex(_:)), "r", [.command, .shift]),
            item("Open Page in Browser", #selector(openInBrowser(_:))),
            item("Show Server Log", #selector(showLog(_:)), "l", [.command, .option]),
            .separator(),
            item("Close", #selector(NSWindow.performClose(_:)), "w"),
        ])
        add("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])
        add("View", [
            item("Reload Page", #selector(reloadPage(_:)), "r"),
            .separator(),
            item("Zoom In", #selector(zoomIn(_:)), "+"),
            item("Zoom Out", #selector(zoomOut(_:)), "-"),
            item("Actual Size", #selector(zoomReset(_:)), "0"),
            .separator(),
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
        ])
        let win = NSMenu(title: "Window")
        win.addItem(item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"))
        win.addItem(item("Zoom", #selector(NSWindow.performZoom(_:))))
        let wtop = NSMenuItem(title: "Window", action: nil, keyEquivalent: "")
        wtop.submenu = win
        main.addItem(wtop)
        NSApp.windowsMenu = win
        NSApp.mainMenu = main
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
