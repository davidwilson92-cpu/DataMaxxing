import Foundation
/// Keep the initial probe even if a tester repeats a failing action. Consecutive
/// identical results retain their first report and an explicit attempt count.
struct PurchaseCheckHistory: Codable {
    struct Entry: Codable {
        let key: String
        let report: String
        let first: Date
        var last: Date
        var count: Int
    }
    private(set) var initial: String?
    private(set) var entries: [Entry] = []
    mutating func append(_ report: String, key: String, initialProbe: Bool = false, at date: Date = Date()) {
        if initialProbe && initial == nil { initial = report; return }
        if entries.last?.key == key {
            entries[entries.count - 1].last = date
            entries[entries.count - 1].count += 1
        } else {
            entries.append(Entry(key: key, report: report, first: date, last: date, count: 1))
            entries = Array(entries.suffix(8))
        }
    }
    var report: String {
        let formatter = ISO8601DateFormatter()
        return ([initial].compactMap { $0 } + entries.map { entry in
            entry.report + (entry.count > 1 ? "\nIdentical completed attempts: \(entry.count)\nFirst: \(formatter.string(from: entry.first))\nLast: \(formatter.string(from: entry.last))" : "")
        }).joined(separator: "\n\n")
    }
}
