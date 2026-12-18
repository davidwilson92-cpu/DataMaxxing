import XCTest
@testable import Zova

final class InboxTests: XCTestCase {
    func testShortlistFiltersBeforeLimitingAndRefillsAfterResolution() {
        var rows: [JSONValue] = [4, 1, 5, 3, 2, 0].map { rank in
            .object(["rank": .integer(rank), "delivery": .string("ready"),
                     "platform": .string(rank % 2 == 0 ? "facebook" : "instagram")])
        }
        func picks(_ platform: String = "") -> [Int] {
            InboxFilter.picks.list(rows, platform: platform).map { $0["rank"].int }
        }
        XCTAssertEqual(picks(), [1, 2, 3])
        XCTAssertEqual(picks("facebook"), [2, 4])
        rows[1]["resolved"] = .bool(true)
        rows[4]["delivery"] = .string("unknown")
        XCTAssertEqual(picks(), [3, 4, 5])
        XCTAssertEqual(InboxFilter.all.list(rows, platform: "").count, 6)
    }

    func testOnlyOpenUnansweredCommentsAwaitReplies() {
        var row = JSONValue.object(["delivery": .string("ready"), "unread": .bool(true), "priority": .string("Needs care")])
        XCTAssertTrue(InboxFilter.unread.includes(row))
        XCTAssertTrue(InboxFilter.awaiting.includes(row))
        XCTAssertTrue(InboxFilter.care.includes(row))
        XCTAssertFalse(InboxFilter.lead.includes(row))
        for value in ["unknown", "sent", "simulated", "sending", ""] {
            row["delivery"] = .string(value)
            XCTAssertFalse(InboxFilter.awaiting.includes(row))
        }
        row["delivery"] = .string("ready")
        row["resolved"] = .bool(true)
        XCTAssertTrue(InboxFilter.resolved.includes(row))
        XCTAssertFalse(InboxFilter.care.includes(row))
        XCTAssertFalse(InboxFilter.awaiting.includes(row))
    }
}
