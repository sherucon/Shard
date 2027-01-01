import AppKit
import SwiftUI

struct RepackImportView: View {
    @StateObject private var model = RepackImportModel()
    @Environment(\.dismiss) private var dismiss
    var initialFolder: URL?
    var onOpenBottle: (URL) -> Void = { _ in }
    @State private var handledInitialFolder = false
    @AppStorage(RepackImportModel.deleteArchivesDefaultsKey) private var deletesArchives = false

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            ScrollView {
                content
                    .padding(20)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            footer
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
        }
        .frame(width: 660, height: 700)
        .task {
            if !handledInitialFolder, let initialFolder {
                handledInitialFolder = true
                model.probeFolder(initialFolder)
            }
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            Image(systemName: "shippingbox.fill")
                .font(.system(size: 28))
                .foregroundStyle(.tint)
            VStack(alignment: .leading, spacing: 2) {
                Text("Add FitGirl Repack")
                    .font(.title2.weight(.semibold))
                Text("Shard unpacks the repack directly into a new Shard bottle for this game. setup.exe is never run.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
            Spacer()
        }
        .padding(20)
    }

    @ViewBuilder
    private var content: some View {
        switch model.stage {
        case .chooseFolder, .probing:
            folderSection
            if model.stage == .probing {
                HStack(spacing: 10) {
                    ProgressView().controlSize(.small)
                    Text("Analyzing repack parts and setup payload…")
                        .foregroundStyle(.secondary)
                }
                .padding(.top, 16)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    Label("Choose a local FitGirl repack folder", systemImage: "folder")
                        .font(.headline)
                    Text("It should contain setup.exe and all fg-*.bin parts. Shard accepts folders you already downloaded; it does not download anything.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
                .padding(.top, 16)
            }
        case .review:
            reviewSection
        case .creatingBottle, .extracting:
            progressSection
        case .done:
            doneSection
        case .cancelled:
            cancelledSection
        case .failed:
            failureSection
        }
    }

    private var folderRow: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Repack folder")
                .font(.headline)
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    if let folder = model.selectedFolder {
                        Text(folder.path)
                            .font(.callout)
                            .textSelection(.enabled)
                            .lineLimit(2)
                            .truncationMode(.middle)
                    } else {
                        Text("No folder selected")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                    }
                }
                Spacer()
                Button("Choose Folder…") {
                    model.chooseRepackFolder()
                }
                .disabled(model.stage == .probing)
            }
        }
    }

    private var folderSection: some View {
        folderRow
    }

    @ViewBuilder
    private var reviewSection: some View {
        folderRow
        Divider().padding(.vertical, 12)
        if let report = model.report {
            reportHeader(report)
            if let errors = report.errors, !errors.isEmpty {
                messageList(errors, icon: "xmark.octagon.fill", color: .red)
                    .padding(.top, 10)
            }
            if let warnings = report.warnings, !warnings.isEmpty {
                messageList(warnings, icon: "exclamationmark.triangle.fill", color: .orange)
                    .padding(.top, 10)
            }
            if let parts = report.parts, !parts.isEmpty {
                partsSection(parts)
                    .padding(.top, 12)
            }
            if report.ok {
                summaryCard(report)
                VStack(alignment: .leading, spacing: 8) {
                    Text("Game name")
                        .font(.headline)
                    TextField("Game name", text: $model.gameName)
                        .textFieldStyle(.roundedBorder)
                        .accessibilityIdentifier("shard.gameName")
                }
                .padding(.top, 14)

                VStack(alignment: .leading, spacing: 8) {
                    Text("Destination")
                        .font(.headline)
                    HStack(alignment: .top, spacing: 12) {
                        Text(model.destination.path)
                            .font(.callout)
                            .textSelection(.enabled)
                            .lineLimit(2)
                            .truncationMode(.middle)
                        Spacer()
                        Button("Choose…") {
                            model.chooseDestination()
                        }
                    }
                    Text(destinationDetail)
                        .font(.caption)
                        .foregroundStyle(model.hasEnoughSpace ? Color.secondary : Color.orange)
                }
                .padding(.top, 14)

                if deletesArchives {
                    Label {
                        Text("Shard creates a new Shard bottle for this game at the destination and extracts the game into it. Each repack part is deleted as soon as it has been extracted. You can turn this off in Settings.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                    } icon: {
                        Image(systemName: "exclamationmark.triangle")
                            .foregroundStyle(.orange)
                    }
                    .padding(.top, 14)
                } else {
                    Label {
                        Text("Shard creates a new Shard bottle for this game at the destination and extracts the game into it. The repack folder is left untouched.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                    } icon: {
                        Image(systemName: "info.circle")
                            .foregroundStyle(.secondary)
                    }
                    .padding(.top, 14)
                }
            }
        }
    }

    private func optionalBinding(_ name: String) -> Binding<Bool> {
        Binding(
            get: { model.selectedOptionalParts.contains(name) },
            set: { enabled in
                if enabled {
                    model.selectedOptionalParts.insert(name)
                } else {
                    model.selectedOptionalParts.remove(name)
                }
            }
        )
    }

    private func partsSection(_ parts: [ShardPartInfo]) -> some View {
        let required = parts.filter { !$0.optional }
        let optional = parts.filter { $0.optional }
        return VStack(alignment: .leading, spacing: 10) {
            Text("Repack files")
                .font(.headline)
            if !required.isEmpty {
                Text("Required files")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                ForEach(required) { part in
                    HStack(spacing: 8) {
                        Image(systemName: part.present ? "checkmark.circle.fill" : "xmark.octagon.fill")
                            .foregroundStyle(part.present ? Color.green : Color.red)
                        Text(part.name)
                            .font(.callout.monospaced())
                        Spacer()
                        Text(part.present ? "Downloaded" : "Missing")
                            .font(.caption)
                            .foregroundStyle(part.present ? Color.secondary : Color.red)
                    }
                }
            }
            if !optional.isEmpty {
                Text("Optional files")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Text("Choose which optional packs to install. Optional packs you did not download are skipped automatically.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                ForEach(optional) { part in
                    HStack(spacing: 8) {
                        if part.present {
                            Toggle(isOn: optionalBinding(part.name)) {
                                Text(part.name)
                                    .font(.callout.monospaced())
                            }
                            .toggleStyle(.checkbox)
                        } else {
                            Image(systemName: "minus.circle")
                                .foregroundStyle(.secondary)
                            Text(part.name)
                                .font(.callout.monospaced())
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(part.present ? "Downloaded" : "Not downloaded (optional)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    .opacity(part.present ? 1 : 0.65)
                }
            }
        }
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(Color(nsColor: .controlBackgroundColor))
        )
    }

    private func reportHeader(_ report: ShardProbeReport) -> some View {
        HStack(spacing: 10) {
            Image(systemName: report.ok ? "checkmark.seal.fill" : "xmark.octagon.fill")
                .foregroundStyle(report.ok ? .green : .red)
                .font(.title3)
            VStack(alignment: .leading, spacing: 2) {
                Text(report.ok ? "FitGirl repack recognized" : "Unsupported or incomplete repack")
                    .font(.headline)
                if report.ok {
                    Text("FreeArc archives and setup payload look compatible.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
    }

    @ViewBuilder
    private func summaryCard(_ report: ShardProbeReport) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            summaryRow("Archives", summaryArchives(report))
            summaryRow("Archive methods", (report.methods ?? []).joined(separator: "  ·  "))
            if let scripts = report.scriptsExpected, !scripts.isEmpty {
                summaryRow("Post-processing", scripts.joined(separator: ", "))
            }
            if let payload = report.payload {
                let tools = payload.tools?.count ?? 0
                let cls = payload.clsPlugins?.count ?? 0
                summaryRow("Extractor payload", "\(tools) tools, \(cls) CLS codec entries")
            }
            if let plan = report.setupPlan, plan.available == true {
                let count = plan.actionCount ?? plan.actions?.count ?? 0
                summaryRow("Install plan", plan.usable == true
                    ? "\(count) ordered setup steps"
                    : "Legacy post-processing fallback")
            }
            if let partManifest = report.partManifest {
                let missing = report.partsMissing ?? []
                summaryRow("Part manifest", missing.isEmpty ? "\(partManifest) — all parts present" : "\(partManifest) — missing \(missing.count)")
            }
        }
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(Color(nsColor: .controlBackgroundColor))
        )
        .padding(.top, 12)
    }

    private func summaryArchives(_ report: ShardProbeReport) -> String {
        let parts = report.archiveCount ?? 0
        let files = report.fileCount ?? 0
        let compressed = report.totalArchiveBytes ?? 0
        let raw = report.totalUncompressedBytes ?? 0
        return "\(parts) parts · \(files) files · \(formatBytes(compressed)) → \(formatBytes(raw))"
    }

    private func summaryRow(_ title: String, _ value: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(title)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
                .frame(width: 120, alignment: .leading)
            Text(value)
                .font(.caption.monospaced())
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func messageList(_ messages: [String], icon: String, color: Color) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(messages, id: \.self) { message in
                Label(message, systemImage: icon)
                    .font(.callout)
                    .foregroundStyle(color)
                    .textSelection(.enabled)
            }
        }
    }

    private var destinationDetail: String {
        let needed = model.requiredBytes + RepackImportModel.freeSpaceMarginBytes
        let free = model.destinationFreeBytes ?? 0
        var text = "Needs up to about \(formatBytes(needed)) free (estimate); destination has \(formatBytes(free)) free."
        if model.usesPeakSpaceEstimate {
            text += " Lower because repack parts are deleted as they are extracted."
        }
        if !model.hasEnoughSpace {
            text += " Not enough free space."
        }
        return text
    }

    private var progressSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline) {
                    Text("Overall installation progress")
                        .font(.caption.weight(.semibold))
                    Spacer()
                    if let overall = model.overallFraction {
                        Text("\(Int(overall * 100))%")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
                if let overall = model.overallFraction {
                    ProgressView(value: overall)
                } else {
                    ProgressView()
                        .progressViewStyle(.linear)
                }
                if !model.overallLabel.isEmpty {
                    Text(model.overallLabel)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                }
            }
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline) {
                    Text("Current part")
                        .font(.caption.weight(.semibold))
                    Spacer()
                    if let fraction = model.progressFraction {
                        Text("\(Int(fraction * 100))%")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
                if let fraction = model.progressFraction {
                    ProgressView(value: fraction)
                } else {
                    ProgressView()
                        .progressViewStyle(.linear)
                }
                Text(model.progressText.isEmpty ? "Working…" : model.progressText)
                    .font(.callout)
                    .textSelection(.enabled)
            }
            HStack(spacing: 6) {
                Text("Elapsed \(formatElapsed(model.elapsedSeconds))")
                Text("·")
                Text(model.secondsSinceUpdate > 5
                     ? "No engine update for \(model.secondsSinceUpdate)s"
                     : "Engine updated \(model.secondsSinceUpdate)s ago")
                    .foregroundStyle(model.secondsSinceUpdate > 5 ? Color.orange : Color.secondary)
            }
            .font(.caption.monospacedDigit())
            .foregroundStyle(.secondary)

            Text("Extracting into a new bottle for \(model.gameName.isEmpty ? "this game" : model.gameName). Large repacks can take a long time; keep the Mac awake and on power.")
                .font(.caption)
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 6) {
                Text("Extraction log")
                    .font(.headline)
                ExtractionLogView(logText: model.logText)
            }
        }
        .padding(.top, 8)
    }

    private var doneSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("Game added to Shard", systemImage: "checkmark.circle.fill")
                .font(.title3.weight(.semibold))
                .foregroundStyle(.green)
            Text("\(model.gameName) was extracted, verified, and added as a new bottle. It is now available in your library.")
                .font(.callout)
            if let url = model.createdBottleURL {
                Text(url.path)
                    .font(.caption.monospaced())
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .lineLimit(2)
                    .truncationMode(.middle)
            }
        }
        .padding(.top, 8)
    }

    private var cancelledSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("Extraction cancelled", systemImage: "xmark.circle.fill")
                .font(.title3.weight(.semibold))
                .foregroundStyle(.secondary)
            // TODO: Add these messages to Localizable.xcstrings with multi-language translations.
            Text(model.repackPartsDeleted
                 ? "The partial bottle and temporary extraction files were removed. Some repack parts had already been deleted, so download the repack again before importing it."
                 : "The partial bottle and temporary extraction files were removed. The repack folder was not modified.")
                .font(.callout)
                .foregroundStyle(.secondary)
        }
        .padding(.top, 8)
    }

    private var failureSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("Could not add this repack", systemImage: "exclamationmark.triangle.fill")
                .font(.title3.weight(.semibold))
                .foregroundStyle(.orange)
            if let error = model.errorMessage {
                Text(error)
                    .font(.callout.monospaced())
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(
                        RoundedRectangle(cornerRadius: 6)
                            .fill(Color(nsColor: .textBackgroundColor))
                    )
            }
            if !model.logText.isEmpty {
                Text("Extraction log")
                    .font(.headline)
                ExtractionLogView(logText: model.logText)
            }
            // TODO: Add these messages to Localizable.xcstrings with multi-language translations.
            Text(model.repackPartsDeleted
                 ? "Some parts of this repack were deleted during an import. Download the repack again before importing it."
                 : "The repack folder was not modified. Check the folder contains setup.exe and all .bin parts.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding(.top, 8)
    }

    private var footer: some View {
        HStack {
            switch model.stage {
            case .chooseFolder, .probing, .review:
                Button("Cancel") {
                    dismiss()
                }
                .keyboardShortcut(.cancelAction)
                Spacer()
                if model.stage == .review {
                    Button("Start Extraction") {
                        model.startImport()
                    }
                    .buttonStyle(.borderedProminent)
                    .keyboardShortcut(.defaultAction)
                    .disabled(!model.canStart)
                    .accessibilityIdentifier("shard.startImport")
                }
            case .creatingBottle, .extracting:
                Spacer()
                if model.stage == .extracting {
                    Button(model.isCancelling ? "Cancelling…" : "Cancel Extraction", role: .destructive) {
                        model.cancelImport()
                    }
                    .disabled(model.isCancelling)
                    .accessibilityIdentifier("shard.cancelExtraction")
                } else {
                    Text("Creating bottle…")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
            case .done:
                Spacer()
                Button("Done") {
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
                if let bottleURL = model.createdBottleURL {
                    Button("Open Bottle") {
                        onOpenBottle(bottleURL)
                        dismiss()
                    }
                    .buttonStyle(.borderedProminent)
                }
            case .cancelled:
                Spacer()
                Button("Close") {
                    dismiss()
                }
                Button("Back to Repack") {
                    model.backToReview()
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.defaultAction)
            case .failed:
                Button("Choose Another Folder") {
                    model.reset()
                }
                Spacer()
                Button("Close") {
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
    }

    private func formatBytes(_ bytes: Int64) -> String {
        ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    private func formatElapsed(_ seconds: Int) -> String {
        let hours = seconds / 3600
        let minutes = (seconds % 3600) / 60
        let secs = seconds % 60
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, secs)
        }
        return String(format: "%02d:%02d", minutes, secs)
    }
}

struct ExtractionLogView: View {
    let logText: String

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text(logText.isEmpty ? "Waiting for engine output…" : logText)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(logText.isEmpty ? .secondary : .primary)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Color.clear
                        .frame(height: 1)
                        .id("logBottom")
                }
                .padding(10)
            }
            .frame(minHeight: 150, maxHeight: 230)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(Color(nsColor: .textBackgroundColor))
            )
            .onChange(of: logText) { _, _ in
                proxy.scrollTo("logBottom", anchor: .bottom)
            }
        }
    }
}

#Preview {
    RepackImportView()
}
