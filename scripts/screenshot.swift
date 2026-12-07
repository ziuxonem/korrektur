// Takes a screenshot of a web page without showing a window (no screen-recording permission needed).
// usage: swift scripts/screenshot.swift URL OUT.png WIDTH HEIGHT [--dark] [--phone] [--wait SEC] [--js CODE]
//   --dark   dark appearance          --phone  iPhone user agent (touch layout)
//   --wait   seconds to let the page settle (MathJax, figures), default 4
//   --js     script to run once the page has settled; the shot is taken 1.5 s later
// Used for the README pictures (scripts/readme_pics.sh); also turns an SVG into a PNG.
import Cocoa
import WebKit

var args = Array(CommandLine.arguments.dropFirst())
func flag(_ f: String) -> Bool { if let i = args.firstIndex(of: f) { args.remove(at: i); return true }; return false }
func option(_ f: String) -> String? {
    guard let i = args.firstIndex(of: f), i + 1 < args.count else { return nil }
    let v = args[i + 1]; args.removeSubrange(i...(i + 1)); return v
}
let dark = flag("--dark"), phone = flag("--phone")
let wait = Double(option("--wait") ?? "4") ?? 4
let js = option("--js")
guard args.count == 4, let url = URL(string: args[0]), let w = Double(args[2]), let h = Double(args[3]) else {
    FileHandle.standardError.write("usage: swift screenshot.swift URL OUT.png WIDTH HEIGHT [--dark] [--phone] [--wait SEC] [--js CODE]\n".data(using: .utf8)!)
    exit(2)
}
struct Options { var out: URL; var w, h, wait: Double; var dark, phone: Bool; var js: String? }
let opts = Options(out: URL(fileURLWithPath: args[1]), w: w, h: h, wait: wait, dark: dark, phone: phone, js: js)

final class Shot: NSObject, WKNavigationDelegate {
    let window: NSWindow
    let web: WKWebView
    let o: Options
    init(_ url: URL, _ o: Options) {
        self.o = o
        let w = o.w, h = o.h
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()          // no saved state from earlier visits
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: w, height: h), configuration: cfg)
        if o.phone {
            web.customUserAgent = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
        }
        window = NSWindow(contentRect: NSRect(x: -10000, y: -10000, width: w, height: h), styleMask: [.borderless], backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: o.dark ? .darkAqua : .aqua)
        super.init()
        window.contentView = web
        window.orderBack(nil)
        web.navigationDelegate = self
        if url.isFileURL { web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent()) } else { web.load(URLRequest(url: url)) }
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        DispatchQueue.main.asyncAfter(deadline: .now() + o.wait) {
            guard let js = self.o.js else { return self.snap() }
            self.web.evaluateJavaScript(js) { _, err in
                if let err = err { FileHandle.standardError.write("js: \(err)\n".data(using: .utf8)!) }
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { self.snap() }
            }
        }
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { fail(error) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { fail(error) }
    func fail(_ e: Error) { FileHandle.standardError.write("load failed: \(e.localizedDescription)\n".data(using: .utf8)!); exit(1) }
    func snap() {
        web.takeSnapshot(with: nil) { img, err in
            guard let img = img, let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
                  let png = rep.representation(using: .png, properties: [:]) else {
                FileHandle.standardError.write("snapshot failed: \(String(describing: err))\n".data(using: .utf8)!); exit(1)
            }
            do { try png.write(to: self.o.out) } catch { FileHandle.standardError.write("\(error)\n".data(using: .utf8)!); exit(1) }
            print("\(self.o.out.path) \(rep.pixelsWide)×\(rep.pixelsHigh)")
            exit(0)
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let shot = Shot(url, opts)
app.run()
