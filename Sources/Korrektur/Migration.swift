import Foundation

/// Korrektur was called TEdit (bundle id local.tedit.app). On the first launch under the new name
/// it takes over TEdit's settings, papers list, access key, cache with the .tex backups, and the
/// pages' unsaved edits. The server moves the same folders too (for the command line).
enum Migration {
    static let oldID = "local.tedit.app"
    static let doneKey = "migratedFromTEdit"
    static let oldAgent = NSHomeDirectory() + "/Library/LaunchAgents/local.tedit.server.plist"

    /// TEdit's background server is still installed (AppDelegate replaces it).
    static var oldServiceInstalled: Bool { FileManager.default.fileExists(atPath: oldAgent) }

    static func fromTEdit() {
        let defaults = UserDefaults.standard
        guard !defaults.bool(forKey: doneKey), let newID = Bundle.main.bundleIdentifier, newID != oldID else { return }
        defer { defaults.set(true, forKey: doneKey) }

        // App settings: recent files, window size. Only into an empty domain.
        if var old = defaults.persistentDomain(forName: oldID), !old.isEmpty,
           (defaults.persistentDomain(forName: newID) ?? [:]).isEmpty {
            old.removeValue(forKey: "shareOnLAN")   // sharing lives in settings.json now
            defaults.setPersistentDomain(old, forName: newID)
        }

        let fm = FileManager.default
        let lib = fm.homeDirectoryForCurrentUser.appendingPathComponent("Library", isDirectory: true)
        // the server's folders (author, recent papers, access key, sharing; cache with backups)
        for (dir, old, new) in [("Application Support", "tedit", "Korrektur"), ("Caches", "tedit", "Korrektur"),
                                // the pages' storage (unsaved edits) and cookies of the app's web views
                                ("WebKit", oldID, newID), ("HTTPStorages", oldID, newID),
                                ("HTTPStorages", oldID + ".binarycookies", newID + ".binarycookies")] {
            let from = lib.appendingPathComponent(dir).appendingPathComponent(old)
            let to = lib.appendingPathComponent(dir).appendingPathComponent(new)
            if fm.fileExists(atPath: from.path), !fm.fileExists(atPath: to.path) {
                try? fm.moveItem(at: from, to: to)
            }
        }
    }
}
