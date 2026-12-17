import AppKit
import WebKit

/// The installed application owns its validator. The web view never navigates
/// to an untrusted site, and a file can leave the window only via a save panel.
@MainActor
final class StudioApp: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate,
  WKScriptMessageHandlerWithReply, WKScriptMessageHandler, NSWindowDelegate
{
  private let home = URL(string: "http://127.0.0.1:49174/studio")!
  private let session = UUID().uuidString + UUID().uuidString
  private var service: Process?
  private var quitting = false
  private var ready = false
  private var persistence = "saved"
  private var editingRequest = false
  private var discardConfirmed = false
  private var window: NSWindow!
  private var web: WKWebView!
  private var spinner: NSProgressIndicator!

  func applicationDidFinishLaunching(_ notification: Notification) {
    buildMenu()
    let settings = WKWebViewConfiguration()
    let bridge = settings.userContentController
    bridge.addScriptMessageHandler(self, contentWorld: .page, name: "saveFile")
    bridge.add(self, name: "printReport")
    bridge.add(self, name: "persistence")
    let visible = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 900)
    let rect = NSRect(
      x: 0, y: 0, width: min(1380, visible.width * 0.94), height: min(960, visible.height * 0.91))
    window = NSWindow(
      contentRect: rect, styleMask: [.titled, .resizable, .closable, .miniaturizable],
      backing: .buffered, defer: false)
    window.delegate = self
    window.title = "Supplier Studio"
    window.minSize = NSSize(width: 440, height: 540)
    window.isReleasedWhenClosed = false
    window.setFrameAutosaveName("SupplierStudioWindow")
    if !window.setFrameUsingName("SupplierStudioWindow") { window.center() }
    web = WKWebView(frame: rect, configuration: settings)
    web.uiDelegate = self
    web.navigationDelegate = self
    web.allowsBackForwardNavigationGestures = true
    web.autoresizingMask = [.width, .height]
    window.contentView = web
    spinner = NSProgressIndicator(
      frame: NSRect(x: rect.midX - 15, y: rect.midY - 15, width: 30, height: 30))
    spinner.style = .spinning
    spinner.autoresizingMask = [.minXMargin, .maxXMargin, .minYMargin, .maxYMargin]
    web.addSubview(spinner)
    spinner.startAnimation(nil)
    window.makeKeyAndOrderFront(nil)
    NSApp.activate(ignoringOtherApps: true)
    launch()
  }
  private func buildMenu() {
    let bar = NSMenu()
    func menu(_ title: String) -> NSMenu {
      let item = NSMenuItem()
      let m = NSMenu(title: title)
      item.submenu = m
      bar.addItem(item)
      return m
    }
    let app = menu("Supplier Studio")
    app.addItem(
      withTitle: "About Supplier Studio",
      action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
    app.addItem(withTitle: "Acknowledgements", action: #selector(credits), keyEquivalent: "")
    app.addItem(.separator())
    app.addItem(
      withTitle: "Hide Supplier Studio", action: #selector(NSApplication.hide(_:)),
      keyEquivalent: "h")
    app.addItem(
      withTitle: "Quit Supplier Studio", action: #selector(NSApplication.terminate(_:)),
      keyEquivalent: "q")
    let edit = menu("Edit")
    for (title, action, key) in [
      ("Undo", "undo:", "z"), ("Redo", "redo:", "Z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
      ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a"),
    ] {
      edit.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
    }
    let view = menu("View")
    view.addItem(withTitle: "Larger Text", action: #selector(larger), keyEquivalent: "=")
    view.addItem(withTitle: "Smaller Text", action: #selector(smaller), keyEquivalent: "-")
    view.addItem(withTitle: "Actual Size", action: #selector(actualSize), keyEquivalent: "0")
    view.addItem(.separator())
    view.addItem(withTitle: "Back", action: #selector(goBack), keyEquivalent: "[")
    view.addItem(withTitle: "Forward", action: #selector(goForward), keyEquivalent: "]")
    let win = menu("Window")
    win.addItem(
      withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
    win.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
    win.addItem(
      withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    NSApp.windowsMenu = win
    NSApp.mainMenu = bar
  }
  @objc func credits() {
    if let file = Bundle.main.url(forResource: "Acknowledgements", withExtension: "txt") {
      NSWorkspace.shared.open(file)
    }
  }
  @objc func larger() { web.pageZoom = min(web.pageZoom + 0.1, 2.0) }
  @objc func smaller() { web.pageZoom = max(web.pageZoom - 0.1, 0.65) }
  @objc func actualSize() { web.pageZoom = 1.0 }
  @objc func goBack() { if web.canGoBack { web.goBack() } }
  @objc func goForward() { if web.canGoForward { web.goForward() } }
  private func launch() {
    guard let resources = Bundle.main.resourceURL else {
      failure("The application resources are missing.")
      return
    }
    let proc = Process()
    let pipe = Pipe()
    proc.executableURL = resources.appendingPathComponent("Validator/StudioService")
    proc.currentDirectoryURL = resources
    proc.environment = [
      "STUDIO_WEB_ROOT": resources.appendingPathComponent("web").path,
      "STUDIO_SESSION": session, "HOME": NSHomeDirectory(), "TMPDIR": NSTemporaryDirectory(),
      "LANG": "en_US.UTF-8",
    ]
    proc.standardOutput = pipe
    proc.standardError = FileHandle.nullDevice
    proc.terminationHandler = { [weak self] _ in
      DispatchQueue.main.async {
        guard let self, !self.quitting else { return }
        self.failure(
          self.ready
            ? "The local validator stopped. Reopen Supplier Studio to return to saved drafts."
            : "The local validator could not start. Close other copies and reopen Supplier Studio. If this continues, check the app installation and local port 49174."
        )
      }
    }
    pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
      let data = handle.availableData
      if data.isEmpty {
        handle.readabilityHandler = nil
        return
      }
      if String(decoding: data, as: UTF8.self).contains("STUDIO_READY") {
        handle.readabilityHandler = nil
        DispatchQueue.main.async { [weak self] in self?.loadWorkspace() }
      }
    }
    service = proc
    do { try proc.run() } catch {
      failure("Could not start the local validator. \(error.localizedDescription)")
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 20) { [weak self] in
      guard let self, !self.ready, !self.quitting else { return }
      self.failure("The local validator did not start. Close other copies and try again.")
    }
  }
  private func loadWorkspace() {
    guard service?.isRunning == true && !quitting else { return }
    var request = URLRequest(url: home, cachePolicy: .reloadIgnoringLocalCacheData)
    request.setValue(session, forHTTPHeaderField: "X-Studio-Session")
    web.load(request)
  }
  private func failure(_ text: String) {
    guard !quitting else { return }
    quitting = true
    let alert = NSAlert()
    alert.messageText = "Supplier Studio could not continue"
    alert.informativeText = text
    alert.runModal()
    NSApp.terminate(nil)
  }
  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
    ready = true
    spinner.removeFromSuperview()
    window.makeFirstResponder(web)
  }
  func webView(
    _ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
    withError error: Error
  ) {
    if (error as NSError).code != NSURLErrorCancelled { failure(error.localizedDescription) }
  }
  func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
    if (error as NSError).code != NSURLErrorCancelled { failure(error.localizedDescription) }
  }
  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { loadWorkspace() }
  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    guard let url = action.request.url else {
      decisionHandler(.cancel)
      return
    }
    if url.scheme == home.scheme && url.host == home.host && url.port == home.port
      && url.path == home.path && service?.isRunning == true
    {
      decisionHandler(.allow)
      return
    }
    if action.navigationType == .linkActivated && url.scheme == "https"
      && ["github.com", "industrialdigitaltwin.io", "industrialdigitaltwin.org", "creativecommons.org"].contains(url.host ?? "")
    {
      NSWorkspace.shared.open(url)
    }
    decisionHandler(.cancel)
  }
  func webView(
    _ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void
  ) {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = false
    panel.canChooseFiles = true
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection
    panel.beginSheetModal(for: window) { answer in
      completionHandler(answer == .OK ? panel.urls : nil)
    }
  }
  private func trusted(_ message: WKScriptMessage) -> Bool {
    let origin = message.frameInfo.securityOrigin
    return message.frameInfo.isMainFrame && origin.host == home.host && origin.port == home.port
      && origin.protocol == "http" && service?.isRunning == true
  }
  func userContentController(
    _ userContentController: WKUserContentController, didReceive message: WKScriptMessage
  ) {
    guard trusted(message) else { return }
    if message.name == "persistence", let status = message.body as? String {
      switch status {
      case "buyer-edit", "buyer-clean": editingRequest = status == "buyer-edit"
      case "saved", "saving", "error": persistence = status
      default: break
      }
      return
    }
    guard message.name == "printReport" else { return }
    let op = web.printOperation(with: NSPrintInfo.shared)
    op.runModal(for: window, delegate: nil, didRun: nil, contextInfo: nil)
  }
  func userContentController(
    _ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
    replyHandler: @escaping (Any?, String?) -> Void
  ) {
    guard trusted(message), message.name == "saveFile",
      let body = message.body as? [String: String], let name = body["name"],
      let payload = body["data"], payload.utf8.count < 50_000_000,
      let bytes = Data(base64Encoded: payload), !name.isEmpty
    else {
      replyHandler(false, nil)
      return
    }
    let panel = NSSavePanel()
    panel.canCreateDirectories = true
    panel.nameFieldStringValue = (name as NSString).lastPathComponent
    panel.beginSheetModal(for: window) { [weak self] answer in
      guard answer == .OK, let url = panel.url else {
        replyHandler(false, nil)
        return
      }
      do {
        try bytes.write(to: url, options: .atomic)
        replyHandler(true, nil)
      } catch {
        if let self { self.window.presentError(error) }
        replyHandler(false, nil)
      }
    }
  }
  private func readyToQuit() -> Bool {
    guard !discardConfirmed, !quitting, editingRequest || persistence != "saved" else { return true }
    let alert = NSAlert()
    alert.alertStyle = .warning
    alert.messageText =
      persistence == "saving" ? "Supplier Studio is still saving" : "Some edits could not be saved"
    alert.informativeText =
      persistence == "saving"
      ? "Wait for the current edit to finish saving before quitting."
      : "Choose Keep working and use History → Back up draft to save a private copy of your work."
    if editingRequest {
      let reminder = "Save the buyer request locally or download it before quitting."
      if persistence == "saved" {
        alert.messageText = "Your buyer request has unsaved changes"
        alert.informativeText = reminder
      } else {
        alert.informativeText += " " + reminder
      }
    }
    alert.addButton(withTitle: "Keep working")
    alert.addButton(withTitle: "Quit anyway")
    discardConfirmed = alert.runModal() == .alertSecondButtonReturn
    return discardConfirmed
  }
  func windowShouldClose(_ sender: NSWindow) -> Bool { readyToQuit() }
  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    readyToQuit() ? .terminateNow : .terminateCancel
  }
  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
  func applicationWillTerminate(_ notification: Notification) {
    quitting = true
    if let service, service.isRunning {
      service.terminate()
      service.waitUntilExit()
    }
  }
}
@main
struct SupplierStudio {
  @MainActor static func main() {
    let app = NSApplication.shared
    let delegate = StudioApp()
    app.delegate = delegate
    app.setActivationPolicy(.regular)
    withExtendedLifetime(delegate) { app.run() }
  }
}
