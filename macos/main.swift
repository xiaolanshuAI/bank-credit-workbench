import AppKit
import WebKit
import Darwin

private typealias Dict = [String: Any]
private typealias Reply = (Any?, String?) -> Void
private let title = "授信报告与反馈"
private let assets = Bundle.main.resourceURL!
private let website = assets.appendingPathComponent("web", isDirectory: true)
private let homePage = website.appendingPathComponent("index.html")
private let channel = "creditHost"

private struct UserIssue: LocalizedError {
    let text: String
    init(_ text: String) { self.text = text }
    var errorDescription: String? { text }
}

// Each request has a private process group. All user data travels on pipes.
private final class Job: @unchecked Sendable {
    private let lock = NSLock()
    private var stopped = false
    private var group: pid_t = 0

    func cancel() {
        lock.lock()
        stopped = true
        if group > 0 { _ = kill(-group, SIGKILL) }
        lock.unlock()
    }
    private func check(_ value: Int32) throws {
        if value != 0 { throw UserIssue("无法启动本机处理程序。请检查应用资源和 Python 运行环境。") }
    }
    private func launch(_ input: Pipe, _ output: Pipe) throws -> pid_t {
        let fm = FileManager.default
        let python = assets.appendingPathComponent("python/bin/python3")
        guard fm.isExecutableFile(atPath: python.path) else {
            throw UserIssue("未找到随应用提供的运行环境，请检查安装包是否完整。")
        }
        let script = assets.appendingPathComponent("scripts/desktop.py")
        var attr: posix_spawnattr_t?
        var files: posix_spawn_file_actions_t?
        try check(posix_spawnattr_init(&attr))
        defer { posix_spawnattr_destroy(&attr) }
        try check(posix_spawn_file_actions_init(&files))
        defer { posix_spawn_file_actions_destroy(&files) }
        try check(posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_CLOEXEC_DEFAULT)))
        try check(posix_spawnattr_setpgroup(&attr, 0))
        try check(posix_spawn_file_actions_adddup2(&files, input.fileHandleForReading.fileDescriptor, STDIN_FILENO))
        try check(posix_spawn_file_actions_adddup2(&files, output.fileHandleForWriting.fileDescriptor, STDOUT_FILENO))
        try check(posix_spawn_file_actions_addopen(&files, STDERR_FILENO, "/dev/null", O_WRONLY, 0))
        if #available(macOS 26.0, *) {
            try check(posix_spawn_file_actions_addchdir(&files, assets.path))
        } else {
            try check(posix_spawn_file_actions_addchdir_np(&files, assets.path))
        }
        let args = [python.path, "-B", script.path]
        var env = ProcessInfo.processInfo.environment
        env.removeValue(forKey: "PYTHONPATH")
        env.removeValue(forKey: "PYTHONHOME")
        env["PYTHONUTF8"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        env["PATH"] = (env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin") + ":/opt/homebrew/bin:/usr/local/bin"
        let argv = args.map { strdup($0) } + [nil]
        let envp = env.map { strdup($0.key + "=" + $0.value) } + [nil]
        defer { argv.forEach { free($0) }; envp.forEach { free($0) } }
        lock.lock()
        defer { lock.unlock() }
        if stopped { throw UserIssue("操作已取消。") }
        var pid: pid_t = 0
        try check(posix_spawn(&pid, python.path, &files, &attr, argv, envp))
        group = pid
        return pid
    }
    func execute(_ request: Dict) throws -> Any {
        let bytes = try JSONSerialization.data(withJSONObject: request)
        let input = Pipe(), output = Pipe()
        let pid = try launch(input, output)
        try? input.fileHandleForReading.close()
        try? output.fileHandleForWriting.close()
        DispatchQueue.global(qos:.userInitiated).async {
            let writer = input.fileHandleForWriting
            try? writer.write(contentsOf: bytes)
            try? writer.close()
        }
        let data = try? output.fileHandleForReading.readToEnd()
        try? output.fileHandleForReading.close()
        var status: Int32 = 0
        while waitpid(pid, &status, 0) < 0 && errno == EINTR {}
        lock.lock()
        group = 0
        let cancelled = stopped
        lock.unlock()
        if cancelled { throw UserIssue("操作已取消。") }
        guard let body = data, let decoded = try? JSONSerialization.jsonObject(with: body) as? Dict else {
            throw UserIssue("本机处理程序未返回有效结果。请检查应用资源及运行环境。")
        }
        guard decoded["ok"] as? Bool == true else {
            throw UserIssue(decoded["error"] as? String ?? "本机处理失败。")
        }
        return decoded["result"] ?? NSNull()
    }
}

private struct ExportFile {
    let name: String
    let data: Data
    init(object: Dict) throws {
        guard let filename = object["name"] as? String, !filename.isEmpty, !filename.hasPrefix("."),
              filename.rangeOfCharacter(from: CharacterSet(charactersIn: "/:").union(.controlCharacters)) == nil,
              filename.utf8.count <= 255, let encoded = object["data"] as? String,
              let bytes = Data(base64Encoded: encoded) else { throw UserIssue("文件名或数据格式无效。") }
        name = filename
        data = bytes
    }
    func write(to file: URL, overwrite: Bool) throws {
        try data.write(to: file, options: overwrite ? .atomic : .withoutOverwriting)
    }
}

@MainActor
private final class Desktop: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandlerWithReply {
    private var window: NSWindow!
    private var web: WKWebView!
    private var pendingPreview: String?
    private var running: [UUID:Job] = [:]
    private var destinations = Set<String>()
    private var dirty = false
    private static let entry = """
    Object.defineProperty(window,"native",{value:Object.freeze({
      async call(action,payload={}){
        try { return await window.webkit.messageHandlers.creditHost.postMessage({action,payload}); }
        catch(e) { throw new Error(e && e.message || String(e)); }
      }
    })});
    """

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.appearance = NSAppearance(named: .aqua)
        setupMenus()
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: channel)
        config.userContentController.addUserScript(WKUserScript(source: Self.entry, injectionTime:.atDocumentStart, forMainFrameOnly:true))
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1280, height: 900)
        let rect = NSRect(x:0,y:0,width:min(1260, max(screen.width - 28, 1020)),height:min(850, max(screen.height - 54,700)))
        window = NSWindow(contentRect:rect, styleMask:[.titled,.closable,.miniaturizable,.resizable], backing:.buffered, defer:false)
        window.contentMinSize = NSSize(width:1020,height:700)
        window.title = title
        window.titlebarAppearsTransparent = true
        window.backgroundColor = .white
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        window.delegate = self
        web = WKWebView(frame:rect,configuration:config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.autoresizingMask = [.width,.height]
        web.allowsLinkPreview = false
        window.contentView = web
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(web)
        NSApp.activate(ignoringOtherApps:true)
        web.loadFileURL(homePage,allowingReadAccessTo:website)
    }

    private func setupMenus() {
        let main = NSMenu()
        func submenu(_ name:String)-> NSMenu {
            let item = NSMenuItem()
            let menu = NSMenu(title:name)
            item.submenu = menu
            main.addItem(item)
            return menu
        }
        let application = submenu(title)
        application.addItem(withTitle:"隐藏"+title,action:#selector(NSApplication.hide(_:)),keyEquivalent:"h")
        application.addItem(withTitle:"退出"+title,action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        let file = submenu("文件")
        file.addItem(withTitle:"关闭窗口",action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        let edit = submenu("编辑")
        for (label, selector, shortcut) in [("撤销","undo:","z"),("重做","redo:","Z"),("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {
            if shortcut == "x" { edit.addItem(.separator()) }
            edit.addItem(withTitle:label,action:NSSelectorFromString(selector),keyEquivalent:shortcut)
        }
        let windows = submenu("窗口")
        windows.addItem(withTitle:"最小化",action:#selector(NSWindow.performMiniaturize(_:)),keyEquivalent:"m")
        windows.addItem(withTitle:"缩放",action:#selector(NSWindow.performZoom(_:)),keyEquivalent:"")
        NSApp.windowsMenu = windows
        NSApp.mainMenu = main
    }
    private func stopJobs() {
        pendingPreview=nil
        running.values.forEach { $0.cancel() }
    }
    private func confirmClose() -> Bool {
#if TEST_MODE
        if CommandLine.arguments.count >= 3 { return true }
#endif
        guard dirty else { return true }
        let warning = NSAlert()
        warning.messageText = "案卷有未保存的修改"
        warning.informativeText = "直接关闭会丢失未保存的内容。可以先返回工作台导出案卷。"
        warning.addButton(withTitle:"返回工作台")
        warning.addButton(withTitle:"放弃修改并关闭")
        if warning.runModal() == .alertSecondButtonReturn {
            dirty = false
            return true
        }
        return false
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool { confirmClose() }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        confirmClose() ? .terminateNow : .terminateCancel
    }
    func applicationWillTerminate(_ notification: Notification) { stopJobs() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool { true }
    func windowWillClose(_ notification: Notification) { stopJobs() }
    private func local(_ url:URL?) -> Bool {
        guard let url = url, url.isFileURL else { return false }
        return url.standardizedFileURL.path == homePage.standardizedFileURL.path
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction:WKNavigationAction, decisionHandler:@escaping(WKNavigationActionPolicy)->Void) {
        decisionHandler(local(navigationAction.request.url) && navigationAction.targetFrame?.isMainFrame == true ? .allow : .cancel)
    }
    func webViewWebContentProcessDidTerminate(_ webView:WKWebView) {
        stopJobs()
        let warning = NSAlert()
        warning.messageText = "页面进程意外中断"
        warning.informativeText = "未另存的内容可能已丢失，请从已保存的案卷恢复。"
        warning.addButton(withTitle:"重新打开")
        warning.beginSheetModal(for:window) { _ in webView.loadFileURL(homePage,allowingReadAccessTo:website) }
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.beginSheetModal(for:window) { response in completionHandler(response == .OK ? panel.urls : nil) }
    }
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let box = NSAlert()
        box.messageText = message
        box.addButton(withTitle:"知道了")
        box.beginSheetModal(for:window) { _ in completionHandler() }
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let box = NSAlert()
        box.messageText = message
        box.addButton(withTitle:"确定")
        box.addButton(withTitle:"取消")
        box.beginSheetModal(for:window) { response in completionHandler(response == .alertFirstButtonReturn) }
    }

    func userContentController(_ userContentController:WKUserContentController, didReceive message:WKScriptMessage, replyHandler:@escaping Reply) {
        guard message.frameInfo.isMainFrame, local(web.url), message.name == channel,
              let params = message.body as? Dict, let action = params["action"] as? String, let payload = params["payload"] as? Dict else {
            replyHandler(nil,"无效的页面请求。")
            return
        }
        switch action {
        case "dirty":
            dirty = payload["value"] as? Bool == true
            window.isDocumentEdited = dirty
            replyHandler(["ok": true],nil)
        case "save": save(payload,replyHandler)
        case "reveal":
            guard let path = payload["path"] as? String, destinations.contains(path), FileManager.default.fileExists(atPath:path) else {
                replyHandler(nil,"文件位置已变化，请重新保存。")
                return
            }
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath:path)])
            replyHandler(["ok":true],nil)
        case "cancel":
            stopJobs()
            replyHandler(["cancelled":running.count],nil)
        default:
            let id = UUID()
            let preparing = action == "preview" || action == "lookupPreview"
            if preparing { pendingPreview = UUID().uuidString + UUID().uuidString }
            let proof = (action == "model" || action == "lookup" || preparing) ? pendingPreview : nil
            if !preparing && action != "needStatus" { pendingPreview = nil }
            let request: Dict = ["action":action,"payload":payload,"hostNonce":proof ?? ""]
            let job = Job()
            running[id] = job
            DispatchQueue.global(qos:.userInitiated).async {
                let result = Result { try job.execute(request) }
                DispatchQueue.main.async {
                    self.running.removeValue(forKey:id)
                    switch result {
                    case .success(let answer): replyHandler(answer,nil)
                    case .failure(let error): replyHandler(nil,error.localizedDescription)
                    }
                }
            }
        }
    }

    private func save(_ payload:Dict,_ reply:@escaping Reply) {
        guard let items = payload["files"] as? [Dict], !items.isEmpty else {
            reply(nil,"没有可保存的文件。")
            return
        }
        do {
            let files = try items.map(ExportFile.init)
            guard Set(files.map{$0.name.precomposedStringWithCanonicalMapping.lowercased()}).count == files.count else {
                throw UserIssue("导出文件重名，请先更改文件名。")
            }
            let panel:NSSavePanel
            if files.count == 1 {
                panel = NSSavePanel()
                panel.nameFieldStringValue = files[0].name
                panel.title = "保存文件"
            } else {
                let folder = NSOpenPanel()
                folder.canChooseDirectories = true
                folder.canChooseFiles = false
                folder.allowsMultipleSelection = false
                folder.prompt = "保存到此处"
                folder.message = "将在此处新建文件夹，保存本次导出的 \(files.count) 个文件。"
                panel = folder
            }
            panel.canCreateDirectories = true
            panel.beginSheetModal(for:window) { response in
                guard response == .OK, let url = panel.url else { reply(["path":""],nil); return }
                do {
                    let destination:URL
                    if files.count == 1 {
                        try files[0].write(to:url, overwrite:true)
                        destination = url
                    } else {
                        let format = DateFormatter()
                        format.locale = Locale(identifier:"en_US_POSIX")
                        format.dateFormat = "yyyyMMdd-HHmmss"
                        let label = "授信资料-"+format.string(from:Date())
                        var folder = url.appendingPathComponent(label,isDirectory:true)
                        var counter = 2
                        while FileManager.default.fileExists(atPath:folder.path) {
                            folder = url.appendingPathComponent(label+"-"+String(counter),isDirectory:true)
                            counter += 1
                        }
                        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
                        for file in files {
                            try file.write(to:folder.appendingPathComponent(file.name),overwrite:false)
                        }
                        destination = folder
                    }
                    self.destinations.insert(destination.path)
                    reply(["path":destination.path],nil)
                } catch { reply(nil,"未能保存全部文件，请检查目标目录权限和磁盘空间。") }
            }
        } catch { reply(nil,error.localizedDescription) }
    }
#if TEST_MODE
    func webView(_ webView: WKWebView,didFinish navigation: WKNavigation!) {
        let args = CommandLine.arguments
        guard args.count >= 3, let js = try? String(contentsOfFile:args[1],encoding:.utf8) else { return }
        DispatchQueue.main.asyncAfter(deadline:.now()+0.5) {
            webView.callAsyncJavaScript(js, arguments:[:],in:nil,in:.page) { result in
                print("Test result: \(result)")
                DispatchQueue.main.asyncAfter(deadline:.now()+0.35) {
                    webView.takeSnapshot(with:nil) { img, error in
                        if let image = img, let data = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data:data), let png = bitmap.representation(using:.png,properties:[:]) {
                            try? png.write(to:URL(fileURLWithPath:args[2]))
                        } else { print("Snapshot failed: \(String(describing:error))") }
                        NSApp.terminate(nil)
                    }
                }
            }
        }
    }
#endif
}

MainActor.assumeIsolated {
    signal(SIGPIPE, SIG_IGN)
    let app = NSApplication.shared
    let delegate = Desktop()
    app.setActivationPolicy(.regular)
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
}
