import XCTest
@testable import Zova

final class InboxTests: XCTestCase {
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
