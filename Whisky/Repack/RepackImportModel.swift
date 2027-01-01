import AppKit
import Darwin
import Foundation
import SwiftUI
import WhiskyKit

@MainActor
final class RepackImportModel: ObservableObject {
    enum Stage: Equatable {
        case chooseFolder
        case probing
        case review
        case creatingBottle
        case extracting
        case done
        case cancelled
        case failed
    }

    /// UserDefaults key for the opt-in "delete repack parts after extracting them" setting.
    nonisolated static let deleteArchivesDefaultsKey = "shardDeleteArchivesAfterExtract"
    /// The engine stops when less than 8 GB is free (MIN_FREE_GB), so keep headroom above that.
    static let freeSpaceMarginBytes: Int64 = 10 << 30
    static let deletedPartsMarkerName = ".shard_parts_deleted"

    @Published var stage: Stage = .chooseFolder
    @Published var selectedFolder: URL?
    @Published var report: ShardProbeReport?
    @Published var gameName: String = ""
    @Published var destination: URL
    @Published var progressText: String = ""
    @Published var progressFraction: Double?
    @Published var errorMessage: String?
    @Published var warningMessage: String?
    @Published var createdBottleURL: URL?
    @Published var logText: String = ""
    @Published var elapsedSeconds: Int = 0
    @Published var secondsSinceUpdate: Int = 0
    @Published var isCancelling: Bool = false
    @Published var selectedOptionalParts: Set<String> = []
    @Published var overallFraction: Double?
    @Published var overallLabel: String = ""

    private var probeTask: Task<Void, Never>?
    private var importTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    private var currentProcess: Process?
    private var stdoutHandle: FileHandle?
    private var stderrHandle: FileHandle?
    private var stdoutURL: URL?
    private var stderrURL: URL?
    private var statusURL: URL?
    private var workDirectory: URL?
    private var currentBottle: Bottle?
    private var currentOutput: URL?
    private var startedAt: Date?
    private var lastStatusDate: Date?

    init() {
        if let env = ProcessInfo.processInfo.environment["SHARD_DESTINATION"], !env.isEmpty {
            destination = URL(fileURLWithPath: env)
        } else if let saved = UserDefaults.standard.url(forKey: "shardDestination") {
            destination = saved
        } else {
            destination = FileManager.default.homeDirectoryForCurrentUser
                .appending(path: "Games")
                .appending(path: "Shard")
        }
    }

    var canStart: Bool {
        guard stage == .review, let report, report.ok else { return false }
        guard (report.missingRequired ?? []).isEmpty else { return false }
        return !gameName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && hasEnoughSpace
    }

    var destinationFreeBytes: Int64? {
        let values = try? destination.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        if let capacity = values?.volumeAvailableCapacityForImportantUsage {
            return capacity
        }
        let existing = nearestExisting(destination)
        let attrs = try? FileManager.default.attributesOfFileSystem(forPath: existing.path)
        return (attrs?[.systemFreeSize] as? NSNumber)?.int64Value
    }

    /// Whether each repack part is deleted once it has been extracted (opt-in setting).
    var deletesArchives: Bool {
        UserDefaults.standard.bool(forKey: Self.deleteArchivesDefaultsKey)
    }

    /// Deleting parts only frees room for the game when both are on the same volume.
    var sourceSharesDestinationVolume: Bool {
        guard let source = selectedFolder else { return false }
        func volume(_ url: URL) -> NSObject? {
            (try? url.resolvingSymlinksInPath().resourceValues(forKeys: [.volumeIdentifierKey]))?
                .volumeIdentifier as? NSObject
        }
        guard let sourceVolume = volume(source),
              let destinationVolume = volume(nearestExisting(destination)) else { return false }
        return sourceVolume.isEqual(destinationVolume)
    }

    /// Whether the lower, delete-as-you-go space estimate applies to this import.
    var usesPeakSpaceEstimate: Bool {
        deletesArchives && sourceSharesDestinationVolume && (report?.peakBytesDeletingParts ?? 0) > 0
    }

    /// Estimated maximum free space the extracted files need during this import.
    var requiredBytes: Int64 {
        if usesPeakSpaceEstimate, let peak = report?.peakBytesDeletingParts {
            return peak
        }
        return report?.totalUncompressedBytes ?? 0
    }

    var hasEnoughSpace: Bool {
        let needed = requiredBytes
        guard needed > 0, let free = destinationFreeBytes else { return true }
        // Repack extraction briefly needs the game plus staging files.
        return free > needed + Self.freeSpaceMarginBytes
    }

    private func nearestExisting(_ url: URL) -> URL {
        var candidate = url
        while !FileManager.default.fileExists(atPath: candidate.path) {
            let parent = candidate.deletingLastPathComponent()
            if parent.path == candidate.path { break }
            candidate = parent
        }
        return candidate
    }

    /// True when an import deleted parts of the selected repack and they are still gone.
    /// The engine lists each part in this hidden file just before deleting it.
    var repackPartsDeleted: Bool {
        guard let folder = selectedFolder else { return false }
        let marker = folder.appendingPathComponent(Self.deletedPartsMarkerName)
        guard let text = try? String(contentsOf: marker, encoding: .utf8) else { return false }
        return text.split(whereSeparator: \.isNewline).contains { line in
            let name = line.trimmingCharacters(in: .whitespaces)
            return !name.isEmpty
                && !FileManager.default.fileExists(atPath: folder.appendingPathComponent(name).path)
        }
    }

    func probeFolder(_ url: URL) {
        selectedFolder = url
        report = nil
        errorMessage = nil
        warningMessage = nil
        progressText = ""
        progressFraction = nil
        stage = .probing
        probeTask?.cancel()
        probeTask = Task { [weak self] in
            do {
                let report = try await Task.detached(priority: .userInitiated) {
                    try ShardEngine.probe(source: url)
                }.value
                guard !Task.isCancelled, let self else { return }
                self.report = report
                let optionalPresent = (report.parts ?? [])
                    .filter { $0.optional && $0.present }
                    .map(\.name)
                self.selectedOptionalParts = Set(optionalPresent)
                let suggested = report.suggestedName?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                self.gameName = suggested.isEmpty ? url.lastPathComponent : suggested
                self.stage = .review
            } catch is CancellationError {
                return
            } catch {
                guard let self else { return }
                self.errorMessage = error.localizedDescription
                self.stage = .failed
            }
        }
    }

    func chooseRepackFolder() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = false
        panel.message = "Choose the FitGirl repack folder containing setup.exe and its .bin parts."
        panel.prompt = "Choose Repack"
        if let folder = selectedFolder {
            panel.directoryURL = folder
        }
        if panel.runModal() == .OK, let url = panel.url {
            probeFolder(url)
        }
    }

    func chooseDestination() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = true
        panel.directoryURL = nearestExisting(destination)
        panel.message = "Choose where Shard should create this game's bottle and extract the game."
        panel.prompt = "Choose Destination"
        if panel.runModal() == .OK, let url = panel.url {
            destination = url
            UserDefaults.standard.set(url, forKey: "shardDestination")
        }
    }

    func startImport() {
        guard canStart, let source = selectedFolder, let report, report.ok else { return }
        let name = gameName.trimmingCharacters(in: .whitespacesAndNewlines)
        let safeName = safeFolderName(name)
        let skippedParts = (report.parts ?? [])
            .filter { $0.optional && !selectedOptionalParts.contains($0.name) }
            .map(\.name)
        stage = .creatingBottle
        errorMessage = nil
        warningMessage = nil
        progressText = "Creating \(name) bottle…"
        progressFraction = nil
        overallFraction = 0
        overallLabel = "Preparing extraction…"
        logText = ""
        elapsedSeconds = 0
        secondsSinceUpdate = 0
        isCancelling = false
        createdBottleURL = nil
        importTask?.cancel()
        importTask = Task { [weak self] in
            guard let self else { return }
            do {
                guard ShardEngine.engineDirectory != nil, ShardEngine.pythonExecutable != nil else {
                    throw ShardEngine.engineDirectory == nil
                        ? ShardEngineError.engineMissing
                        : ShardEngineError.pythonMissing
                }
                guard ShardEngine.decoderWineRoot != nil else {
                    throw NSError(
                        domain: "Shard", code: 1,
                        userInfo: [NSLocalizedDescriptionKey:
                            "Shard's Wine runtime is not installed. Complete setup before adding a game."]
                    )
                }
                let parent = self.destination
                let bottleDir = self.uniqueBottleDirectory(in: parent, name: safeName)
                let bottle = try await BottleVM.shared.createBottleAt(
                    bottleName: name,
                    parentURL: parent,
                    bottleDir: bottleDir
                )
                self.currentBottle = bottle
                let games = bottle.url.appending(path: "drive_c").appending(path: "Games")
                try FileManager.default.createDirectory(at: games, withIntermediateDirectories: true)
                let output = games.appending(path: safeName)
                self.currentOutput = output
                let work = try ShardEngine.makeWorkDirectory(
                    named: "extract-" + self.slug(name),
                    reset: true
                )
                try self.launchExtraction(source: source, output: output, work: work, skip: skippedParts)
            } catch {
                self.errorMessage = error.localizedDescription
                self.stage = .failed
            }
        }
    }

    private func uniqueBottleDirectory(in parent: URL, name: String) -> URL {
        var candidate = parent.appending(path: name)
        var index = 2
        while FileManager.default.fileExists(atPath: candidate.path) {
            candidate = parent.appending(path: "\(name) \(index)")
            index += 1
        }
        return candidate
    }

    private func launchExtraction(source: URL, output: URL, work: URL, skip: [String]) throws {
        guard let engine = ShardEngine.engineDirectory,
              let python = ShardEngine.pythonExecutable else {
            throw ShardEngineError.engineMissing
        }
        let stdout = work.appending(path: "engine.stdout")
        let stderr = work.appending(path: "engine.stderr")
        FileManager.default.createFile(atPath: stdout.path, contents: nil)
        FileManager.default.createFile(atPath: stderr.path, contents: nil)
        let outHandle = try FileHandle(forWritingTo: stdout)
        let errHandle = try FileHandle(forWritingTo: stderr)
        let process = Process()
        process.executableURL = python
        var arguments = [
            engine.appending(path: "shard_engine.py").path,
            "extract", source.path, output.path,
            "--work", work.path,
            "--jobs", "4"
        ]
        if !skip.isEmpty {
            arguments.append(contentsOf: ["--skip", skip.joined(separator: ",")])
        }
        if deletesArchives {
            arguments.append("--delete-archives")
        }
        process.arguments = arguments
        process.environment = ShardEngine.environment(work: work)
        process.currentDirectoryURL = engine
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = outHandle
        process.standardError = errHandle
        process.terminationHandler = { [weak self] proc in
            let code = proc.terminationStatus
            Task { @MainActor [weak self] in
                await self?.finishExtraction(exitCode: code)
            }
        }
        stage = .extracting
        progressText = "Preparing decoder payload…"
        progressFraction = nil
        overallFraction = 0
        overallLabel = "Preparing decoder payload…"
        stdoutHandle = outHandle
        stderrHandle = errHandle
        stdoutURL = stdout
        stderrURL = stderr
        statusURL = work.appending(path: "status.json")
        workDirectory = work
        startedAt = Date()
        lastStatusDate = nil
        logText = ""
        do {
            try process.run()
        } catch {
            try? outHandle.close()
            try? errHandle.close()
            throw ShardEngineError.launchFailed(error.localizedDescription)
        }
        currentProcess = process
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(450))
                guard let self, !Task.isCancelled else { return }
                self.readProgress()
            }
        }
    }

    private func readProgress() {
        guard !isCancelling else { return }
        if let statusURL = statusURL, let status = ShardEngine.readStatus(at: statusURL) {
            if let updated = status.updated {
                lastStatusDate = Date(timeIntervalSince1970: updated)
            }
            apply(status)
        }
        if let stderrURL = stderrURL {
            let text = (try? String(contentsOf: stderrURL, encoding: .utf8)) ?? logText
            if text != logText {
                logText = text
            }
        }
        if let startedAt {
            elapsedSeconds = max(0, Int(Date().timeIntervalSince(startedAt)))
        }
        let reference = lastStatusDate ?? startedAt ?? Date()
        secondsSinceUpdate = max(0, Int(Date().timeIntervalSince(reference)))
    }

    private func apply(_ status: ShardStatus) {
        let phase = status.phase ?? ""
        if let error = status.error, !error.isEmpty {
            errorMessage = error
            return
        }
        if let overall = status.overallFraction {
            overallFraction = overall
        }
        if let idx = status.archiveIndex, let count = status.archiveCount, count > 0 {
            let arc = status.archive.map { " — \($0)" } ?? ""
            overallLabel = "Part \(idx) of \(count)\(arc)"
        }
        if phase == "done" {
            progressText = "Finishing up…"
            overallFraction = 1
            overallLabel = "Done"
            return
        }
        if phase.hasSuffix(": decoding") || phase.hasSuffix(": starting") {
            progressFraction = nil
            progressText = "\(phase) — waiting for decoder output…"
            return
        }
        if phase.hasPrefix("post-processing") {
            progressText = phase.replacingOccurrences(of: "post-processing:", with: "Post-processing:")
            progressFraction = nil
            overallFraction = 1
            overallLabel = "Extraction complete — post-processing"
            return
        }
        if phase.hasPrefix("cleaning") {
            progressText = "Cleaning FitGirl staging files…"
            progressFraction = nil
            overallFraction = 1
            overallLabel = "Extraction complete — cleaning up"
            return
        }
        if phase.hasPrefix("checking repack parts") {
            let archive = status.archive ?? ""
            progressText = archive.isEmpty ? "Checking repack parts…" : "Checking \(archive)…"
            progressFraction = status.fraction
            overallFraction = 0
            overallLabel = "Checking repack parts before extraction"
            return
        }
        if phase.hasPrefix("preparing") {
            progressText = "Preparing decoder payload…"
            progressFraction = nil
            return
        }
        if phase.hasPrefix("verifying") {
            progressText = "Verifying extracted files…"
            progressFraction = nil
            overallFraction = 1
            overallLabel = "Verifying extracted files…"
            return
        }
        if let fraction = status.fraction {
            progressFraction = fraction
            let archive = status.archive ?? ""
            if let file = status.file, !file.isEmpty {
                progressText = "Extracting \(archive) — \(file)"
            } else {
                progressText = "Extracting \(archive) — \(phase)"
            }
        } else if !phase.isEmpty {
            progressText = phase
        }
    }

    func cancelImport() {
        guard stage == .extracting, !isCancelling else { return }
        isCancelling = true
        progressText = "Cancelling extraction…"
        progressFraction = nil
        if let process = currentProcess {
            process.terminate()
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(5))
                guard let self, self.isCancelling, let proc = self.currentProcess, proc.isRunning else { return }
                kill(proc.processIdentifier, SIGKILL)
            }
        }
    }

    private func finishExtraction(exitCode: Int32) async {
        pollTask?.cancel()
        pollTask = nil
        currentProcess = nil
        try? stdoutHandle?.close()
        try? stderrHandle?.close()
        stdoutHandle = nil
        stderrHandle = nil
        if let stderrURL, let text = try? String(contentsOf: stderrURL, encoding: .utf8), !text.isEmpty {
            logText = text
        }
        if isCancelling {
            await cleanupCancelledImport()
            isCancelling = false
            progressText = ""
            progressFraction = nil
            overallFraction = nil
            overallLabel = ""
            elapsedSeconds = 0
            secondsSinceUpdate = 0
            stage = .cancelled
            return
        }
        var result: ShardExtractResult?
        if let stdoutURL {
            result = try? ShardEngine.parseResult(ShardExtractResult.self, stdout: stdoutURL)
        }
        if exitCode == 0, let result, result.ok {
            progressText = "Scanning installed game…"
            progressFraction = 1
            if let bottle = currentBottle {
                await bottle.updateInstalledPrograms()
                pinGameExecutable(result: result, bottle: bottle)
                createdBottleURL = bottle.url
            }
            stage = .done
            progressText = "Done"
            overallFraction = 1
            overallLabel = "Installation complete"
            return
        }
        let stderrText = stderrURL.flatMap { try? String(contentsOf: $0, encoding: .utf8) } ?? ""
        let tail = stderrText.split(whereSeparator: \.isNewline).suffix(8).joined(separator: "\n")
        errorMessage = result?.error ?? (tail.isEmpty ? "Extraction failed (exit \(exitCode))." : tail)
        stage = .failed
    }

    /// Pins the primary game executable so the bottle opens with the game on
    /// its pinned-program grid instead of requiring the user to find it.
    private func pinGameExecutable(result: ShardExtractResult, bottle: Bottle) {
        guard let relative = result.gameExecutable, !relative.isEmpty else { return }
        let outputPath = result.output ?? currentOutput?.path
        guard let outputPath, !outputPath.isEmpty else { return }
        let target = URL(fileURLWithPath: outputPath).appendingPathComponent(relative)
        let targetPath = target.standardizedFileURL.path
        guard FileManager.default.fileExists(atPath: targetPath) else { return }
        if let program = bottle.programs.first(where: {
            $0.url.standardizedFileURL.path.caseInsensitiveCompare(targetPath) == .orderedSame
        }) {
            program.pinned = true
            return
        }
        let name = target.deletingPathExtension().lastPathComponent
        let alreadyPinned = bottle.settings.pins.contains {
            $0.url?.standardizedFileURL.path.caseInsensitiveCompare(targetPath) == .orderedSame
        }
        guard !alreadyPinned else { return }
        bottle.settings.pins.append(PinnedProgram(name: name, url: target))
    }

    private func cleanupCancelledImport() async {
        if let bottle = currentBottle {
            Wine.killBottle(bottle: bottle)
            try? await Task.sleep(for: .milliseconds(400))
            try? BottleOperations.remove(
                bottleAt: bottle.url,
                deleteFiles: true,
                registry: BottleVM.shared
            )
            currentBottle = nil
        }
        if let workDirectory {
            try? FileManager.default.removeItem(at: workDirectory)
        }
        currentOutput = nil
        createdBottleURL = nil
        workDirectory = nil
    }

    func backToReview() {
        guard report != nil else {
            reset()
            return
        }
        errorMessage = nil
        warningMessage = nil
        progressText = ""
        progressFraction = nil
        overallFraction = nil
        overallLabel = ""
        logText = ""
        elapsedSeconds = 0
        secondsSinceUpdate = 0
        createdBottleURL = nil
        currentBottle = nil
        isCancelling = false
        if let folder = selectedFolder {
            // Always check the folder again: the run that just ended may have deleted parts,
            // and the old report would still say they are all present.
            probeFolder(folder)
            return
        }
        stage = .review
    }

    func safeFolderName(_ name: String) -> String {
        let cleaned = name
            .replacingOccurrences(of: "/", with: "-")
            .replacingOccurrences(of: ":", with: "-")
            .replacingOccurrences(of: "\\", with: "-")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return cleaned.isEmpty ? "Game" : cleaned
    }

    private func slug(_ name: String) -> String {
        let allowed = CharacterSet.alphanumerics
        let scalars = name.lowercased().unicodeScalars.map { allowed.contains($0) ? Character($0) : "-" }
        let raw = String(scalars)
        let collapsed = raw.split(separator: "-").joined(separator: "-")
        return collapsed.isEmpty ? "game" : collapsed
    }

    func reset() {
        probeTask?.cancel()
        pollTask?.cancel()
        importTask?.cancel()
        selectedFolder = nil
        report = nil
        gameName = ""
        errorMessage = nil
        warningMessage = nil
        progressText = ""
        progressFraction = nil
        overallFraction = nil
        overallLabel = ""
        logText = ""
        elapsedSeconds = 0
        secondsSinceUpdate = 0
        isCancelling = false
        selectedOptionalParts = []
        createdBottleURL = nil
        currentBottle = nil
        workDirectory = nil
        stage = .chooseFolder
    }
}
