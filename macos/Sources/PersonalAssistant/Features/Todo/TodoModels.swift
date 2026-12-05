import SwiftUI

// Mirrors /api/tasks/* for the To-Do List (projects, overview, quick add, AI helpers).

struct TodoProject: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var icon: String?
    var color: String?
    var position: Double?
    var openCount: Int
    var doneCount: Int

    var tint: Color { EventColor.named(color) }
    var symbol: String { icon ?? "list.bullet" }
}

struct TaskOverview: Codable, Sendable {
    var date: String
    var greeting: String
    var remainingToday: Int
    var highPriorityToday: Int
    var overdue: Int
    var doneToday: Int
    var nextDeadline: Date?
    var nextDeadlineTitle: String?
    var weekDone: Int
    var weekTotal: Int
    var counts: [String: Int]
}

struct ParsedTask: Codable, Sendable, Equatable {
    var title: String
    var priority: Priority?
    var projectId: Int?
    var project: String?
    var tags: [String]
    var `repeat`: String?
    var repeatEvery: Int?
    var dueAt: Date?
    var dueHasTime: Bool?
}

struct PlanBlock: Codable, Identifiable, Hashable, Sendable {
    var taskId: Int
    var title: String
    var priority: Priority
    var startAt: Date
    var endAt: Date
    var minutes: Int
    var estimated: Bool
    var id: Int { taskId }
}

struct PlanRef: Codable, Hashable, Sendable {
    var taskId: Int
    var title: String
}

struct DayPlan: Codable, Sendable {
    var blocks: [PlanBlock]
    var skipped: [PlanRef]
    var freeMinutes: Int
    var summary: String
}

struct NextSuggestion: Codable, Sendable {
    var taskId: Int?
    var title: String?
    var reason: String
}

struct PrioritySuggestion: Codable, Sendable {
    var priority: Priority
    var label: String
    var reason: String
    var source: String
}

struct StepSuggestions: Codable, Sendable { var steps: [String] }
struct RestoreRef: Codable, Sendable { var restoreId: Int }
struct ProjectDeleteResult: Codable, Sendable { var tasks: Int }

/// Where the To-Do List is looking.
enum TodoPlace: Hashable {
    case inbox, today, upcoming, all, completed, project(Int)

    static let smart: [TodoPlace] = [.inbox, .today, .upcoming, .all, .completed]

    var title: String {
        switch self {
        case .inbox: "Inbox"
        case .today: "Today"
        case .upcoming: "Upcoming"
        case .all: "All Tasks"
        case .completed: "Completed"
        case .project: "Project"
        }
    }

    var icon: String {
        switch self {
        case .inbox: "tray"
        case .today: "star"
        case .upcoming: "calendar"
        case .all: "tray.full"
        case .completed: "checkmark.circle"
        case .project: "list.bullet"
        }
    }

    var countKey: String {
        switch self {
        case .inbox: "inbox"
        case .today: "today"
        case .upcoming: "upcoming"
        case .all: "all"
        case .completed: "completed"
        case .project: ""
        }
    }

    var projectId: Int? { if case .project(let id) = self { id } else { nil } }
    /// Lists where dragging rows changes their saved order.
    var reorderable: Bool { [.inbox, .all].contains(self) || projectId != nil }
}

enum TodoSort: String, CaseIterable, Identifiable {
    case smart, manual = "position", due = "due_at", priority = "-priority", created = "-created_at", title
    var id: String { rawValue }
    var label: String {
        switch self {
        case .smart: "Smart"
        case .manual: "Manual (drag)"
        case .due: "Due date"
        case .priority: "Priority"
        case .created: "Newest"
        case .title: "Alphabetical"
        }
    }
}

enum DueFilter: String, CaseIterable, Identifiable {
    case overdue = "Overdue", today = "Due today", week = "Next 7 days", noDate = "No date"
    var id: String { rawValue }
}

enum StatusFilter: String, CaseIterable, Identifiable {
    case notStarted = "Not started", inProgress = "In progress", paused = "Paused"
    var id: String { rawValue }
    var status: TaskStatus {
        switch self {
        case .notStarted: .notStarted
        case .inProgress: .inProgress
        case .paused: .paused
        }
    }
}

enum RepeatRule: String, CaseIterable, Identifiable {
    case daily, weekdays, weekly, monthly, yearly
    var id: String { rawValue }
    var label: String {
        switch self {
        case .daily: "Every day"
        case .weekdays: "Every weekday"
        case .weekly: "Every week"
        case .monthly: "Every month"
        case .yearly: "Every year"
        }
    }
    static func label(_ raw: String?, every: Int?) -> String? {
        guard let raw, let r = RepeatRule(rawValue: raw) else { return nil }
        if let n = every, n > 1 {
            let unit = ["daily": "days", "weekly": "weeks", "monthly": "months", "yearly": "years"][raw] ?? ""
            return "Every \(n) \(unit)"
        }
        return r.label
    }
}

enum ReminderChoice {
    static let options: [(Int?, String)] = [(nil, "None"), (0, "At due time"), (5, "5 min before"),
                                           (15, "15 min before"), (30, "30 min before"), (60, "1 hour before"),
                                           (120, "2 hours before"), (1440, "1 day before")]
    static func label(_ m: Int?) -> String { options.first { $0.0 == m }?.1 ?? "\(m ?? 0) min before" }
}

enum ProjectIcons {
    static let all = ["list.bullet", "folder", "briefcase", "graduationcap", "book", "house", "cart", "heart",
                      "dumbbell", "airplane", "dollarsign.circle", "paintbrush", "laptopcomputer", "leaf", "music.note",
                      "person.2", "star", "flag", "lightbulb", "wrench.and.screwdriver"]

    /// A readable name for VoiceOver and the tooltip (not the SF Symbol identifier).
    static func name(_ icon: String) -> String {
        ["list.bullet": "List", "folder": "Folder", "briefcase": "Briefcase", "graduationcap": "Graduation cap",
         "book": "Book", "house": "House", "cart": "Cart", "heart": "Heart", "dumbbell": "Dumbbell",
         "airplane": "Airplane", "dollarsign.circle": "Money", "paintbrush": "Paintbrush", "laptopcomputer": "Laptop",
         "leaf": "Leaf", "music.note": "Music", "person.2": "People", "star": "Star", "flag": "Flag",
         "lightbulb": "Light bulb", "wrench.and.screwdriver": "Tools"][icon] ?? icon
    }
}

extension TaskItem {
    /// "Today", "Tomorrow 5:00 PM", "Fri, Dec 4"… (date-only tasks have no time).
    var dueLabel: String? {
        guard let d = dueAt else { return nil }
        if isDateOnly {
            let cal = AppTime.calendar
            if cal.isDateInToday(d) { return "Today" }
            if cal.isDateInTomorrow(d) { return "Tomorrow" }
            if cal.isDateInYesterday(d) { return "Yesterday" }
            let sameYear = cal.component(.year, from: d) == cal.component(.year, from: .now)
            return AppTime.date(d, year: !sameYear, weekday: sameYear)
        }
        return d.relativeDue
    }

    func isDue(before end: Date) -> Bool { (dueAt.map { $0 < end }) ?? false }
}
