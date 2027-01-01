import Foundation
import WhiskyKit

struct ShardArchiveInfo: Decodable, Identifiable, Sendable {
    var id: String { name }
    let name: String
    let bytes: Int64?
    let blocks: Int?
    let files: Int?
    let rawBytes: Int64?
    let methods: [String]?
}

struct ShardPayloadInfo: Decodable, Sendable {
    let extracted: Bool?
    let tools: [String]?
    let clsPlugins: [String]?
    let hasArcIni: Bool?
    let hasUnarc: Bool?
}

struct ShardPartInfo: Decodable, Identifiable, Sendable {
    var id: String { name }
    let name: String
    let optional: Bool
    let present: Bool
}

struct ShardSetupActionInfo: Decodable, Sendable {
    let kind: String?
    let label: String?
}

struct ShardSetupPlanInfo: Decodable, Sendable {
    let available: Bool?
    let usable: Bool?
    let actionCount: Int?
    let actions: [ShardSetupActionInfo]?
    let warnings: [String]?
    let errors: [String]?
}

struct ShardProbeReport: Decodable, Sendable {
    let ok: Bool
    let source: String?
    let suggestedName: String?
    let archives: [ShardArchiveInfo]?
    let archiveCount: Int?
    let totalArchiveBytes: Int64?
    let totalUncompressedBytes: Int64?
    /// Peak free space needed when each part is deleted right after it is extracted.
    let peakBytesDeletingParts: Int64?
    let fileCount: Int?
    let methods: [String]?
    let payload: ShardPayloadInfo?
    let setupPlan: ShardSetupPlanInfo?
    let scriptsExpected: [String]?
    let md5Manifests: [String]?
    let partManifest: String?
    let parts: [ShardPartInfo]?
    let partsMissing: [String]?
    let missingRequired: [String]?
    let missingOptional: [String]?
    let warnings: [String]?
    let errors: [String]?
}

struct ShardExtractResult: Decodable, Sendable {
    let ok: Bool
    let source: String?
    let output: String?
    let work: String?
    let postprocessed: Bool?
    let gameExecutable: String?
    let seconds: Int?
    let error: String?
}

struct ShardStatus: Decodable, Sendable {
    let phase: String?
    let archive: String?
    let archiveIndex: Int?
    let archiveCount: Int?
    let file: String?
    let written: Int64?
    let total: Int64?
    let overallDone: Int64?
    let overallTotal: Int64?
    let seconds: Int?
    let error: String?
    let updated: Double?

    var fraction: Double? {
        guard let written, let total, total > 0 else { return nil }
        return min(max(Double(written) / Double(total), 0), 1)
    }

    var overallFraction: Double? {
        guard let overallDone, let overallTotal, overallTotal > 0 else { return nil }
        return min(max(Double(overallDone) / Double(overallTotal), 0), 1)
    }
}

enum ShardEngineError: LocalizedError {
    case engineMissing
    case pythonMissing
    case launchFailed(String)
    case invalidResult(String)

    var errorDescription: String? {
        switch self {
        case .engineMissing:
            "The Shard extraction engine is missing from this build."
        case .pythonMissing:
            "No Python 3 runtime was found for the Shard extraction engine."
        case let .launchFailed(message):
            "Could not start the extraction engine: \(message)"
        case let .invalidResult(message):
            "The extraction engine returned an unreadable result: \(message)"
        }
    }
}

enum ShardEngine {
    static let resultPrefix = "SHARD_RESULT "

    static var engineDirectory: URL? {
        if let env = ProcessInfo.processInfo.environment["SHARD_ENGINE_DIR"] {
            let url = URL(fileURLWithPath: env)
            if FileManager.default.fileExists(atPath: url.appendingPathComponent("shard_engine.py").path) {
                return url
            }
        }
        if let res = Bundle.main.resourceURL?.appendingPathComponent("ShardEngine"),
           FileManager.default.fileExists(atPath: res.appendingPathComponent("shard_engine.py").path) {
            return res
        }
        return nil
    }

    static var pythonExecutable: URL? {
        if let engine = engineDirectory {
            let bundled = engine.appendingPathComponent("tools/python/bin/python3")
            if FileManager.default.isExecutableFile(atPath: bundled.path) {
                return bundled
            }
        }
        for path in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
            if FileManager.default.isExecutableFile(atPath: path) {
                return URL(fileURLWithPath: path)
            }
        }
        return nil
    }

    /// The Wine prefix root used only for the repack's decoder executables.
    /// Shard uses only its own ShardWine runtime.
    static var decoderWineRoot: URL? {
        let root = WhiskyWineInstaller.libraryFolder.appending(path: "Wine")
        let wine = root.appendingPathComponent("bin/wine")
        let server = root.appendingPathComponent("bin/wineserver")
        guard FileManager.default.isExecutableFile(atPath: wine.path),
              FileManager.default.isExecutableFile(atPath: server.path)
        else { return nil }
        return root
    }

    static func workRoot() -> URL {
        WhiskyWineInstaller.applicationFolder.appendingPathComponent("RepackWork")
    }

    static func makeWorkDirectory(named name: String, reset: Bool) throws -> URL {
        let url = workRoot().appendingPathComponent(name)
        if reset {
            try? FileManager.default.removeItem(at: url)
        }
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    static func environment(work: URL) -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        if let engine = engineDirectory {
            env["PORTER_TOOLS"] = engine.appendingPathComponent("tools").path
        }
        env["PORTER_HOME"] = work.path
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        if let wine = decoderWineRoot {
            env["PORTER_DECODER_WINE"] = wine.path
        }
        let basePath = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PATH"] = basePath + ":" + (env["PATH"] ?? "")
        return env
    }

    static func runProcess(
        _ executable: URL,
        arguments: [String],
        environment: [String: String],
        currentDirectory: URL?,
        stdout: URL,
        stderr: URL
    ) throws -> Int32 {
        for url in [stdout, stderr] {
            FileManager.default.createFile(atPath: url.path, contents: nil)
        }
        let outHandle = try FileHandle(forWritingTo: stdout)
        let errHandle = try FileHandle(forWritingTo: stderr)
        defer {
            try? outHandle.close()
            try? errHandle.close()
        }
        let process = Process()
        process.executableURL = executable
        process.arguments = arguments
        process.environment = environment
        process.currentDirectoryURL = currentDirectory
        process.standardOutput = outHandle
        process.standardError = errHandle
        process.standardInput = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            throw ShardEngineError.launchFailed(error.localizedDescription)
        }
        process.waitUntilExit()
        return process.terminationStatus
    }

    static func parseResult<T: Decodable>(_ type: T.Type, stdout: URL) throws -> T {
        let text = (try? String(contentsOf: stdout, encoding: .utf8)) ?? ""
        guard let line = text.split(whereSeparator: \.isNewline)
            .last(where: { $0.hasPrefix(resultPrefix) }) else {
            throw ShardEngineError.invalidResult("missing result line")
        }
        let json = String(line.dropFirst(resultPrefix.count))
        do {
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            return try decoder.decode(type, from: Data(json.utf8))
        } catch {
            throw ShardEngineError.invalidResult(error.localizedDescription)
        }
    }

    static func probe(source: URL) throws -> ShardProbeReport {
        guard let engine = engineDirectory else { throw ShardEngineError.engineMissing }
        guard let python = pythonExecutable else { throw ShardEngineError.pythonMissing }
        let slug = source.lastPathComponent.replacingOccurrences(of: "/", with: "-")
        let work = try makeWorkDirectory(named: "probe-" + slug, reset: true)
        let stdout = work.appendingPathComponent("probe.stdout")
        let stderr = work.appendingPathComponent("probe.stderr")
        _ = try runProcess(
            python,
            arguments: [engine.appendingPathComponent("shard_engine.py").path,
                        "probe", source.path, "--work", work.path],
            environment: environment(work: work),
            currentDirectory: engine,
            stdout: stdout,
            stderr: stderr
        )
        do {
            return try parseResult(ShardProbeReport.self, stdout: stdout)
        } catch {
            let errText = (try? String(contentsOf: stderr, encoding: .utf8)) ?? ""
            let detail = errText.split(whereSeparator: \.isNewline).last.map(String.init) ?? error.localizedDescription
            throw ShardEngineError.invalidResult(detail)
        }
    }

    static func readStatus(at url: URL) -> ShardStatus? {
        guard let data = try? Data(contentsOf: url) else { return nil }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try? decoder.decode(ShardStatus.self, from: data)
    }
}
