// swift-tools-version:6.0
import PackageDescription

let package = Package(
    name: "Korrektur",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(name: "Korrektur", path: "Sources/Korrektur")
    ],
    swiftLanguageModes: [.v5]
)
