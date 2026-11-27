// swift-tools-version: 6.0
// Open this file in Xcode (File > Open > Package.swift) to run the app in development.
// scripts/build_app.sh turns the release build into sudoAI.app. ("PersonalAssistant" is only the internal module name.)
import PackageDescription

let package = Package(
    name: "PersonalAssistant",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(
            name: "PersonalAssistant",
            path: "Sources/PersonalAssistant"
        ),
        // Local helper for the backend: OCR with Apple's Vision framework (copied into the app bundle).
        .executableTarget(
            name: "SudoAIHelper",
            path: "Sources/SudoAIHelper"
        ),
        .testTarget(
            name: "PersonalAssistantTests",
            dependencies: ["PersonalAssistant"],
            path: "Tests/PersonalAssistantTests",
            resources: [.copy("Fixtures")]
        ),
    ]
)
