import Foundation

// MARK: Schedule

struct EventItem: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var description: String?
    var startAt: Date
    var endAt: Date
    var category: String?
    var location: String?
    var courseId: Int?
    var taskId: Int?
    var completed: Bool
}

struct EventInput: Encodable, Sendable {
    var title: String
    var description: String?
    var startAt: Date
    var endAt: Date
    var category: String?
    var location: String?
    var courseId: Int?
    var completed: Bool = false

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(title, forKey: .title)
        try c.encode(description, forKey: .description)
        try c.encode(startAt, forKey: .startAt)
        try c.encode(endAt, forKey: .endAt)
        try c.encode(category, forKey: .category)
        try c.encode(location, forKey: .location)
        try c.encode(courseId, forKey: .courseId)
        try c.encode(completed, forKey: .completed)
    }
    enum CodingKeys: String, CodingKey { case title, description, startAt, endAt, category, location, courseId, completed }
}

struct ScheduleItem: Codable, Identifiable, Hashable, Sendable {
    var id: String
    var kind: String  // event | class
    var eventId: Int?
    var courseId: Int?
    var title: String
    var startAt: Date
    var endAt: Date
    var category: String?
    var location: String?
    var completed: Bool
    var conflictsWith: [String]
    // Google Calendar items
    var googleRef: Int?
    var calendarId: String?
    var calendarName: String?
    var color: String?
    var allDay: Bool?
    var recurring: Bool?
    var transparent: Bool?
    var writable: Bool?
    var isClass: Bool { kind == "class" }
    var isGoogle: Bool { kind == "google" }
    var isAllDay: Bool { allDay == true }
}

// MARK: School

struct CourseMeeting: Codable, Hashable, Sendable, Identifiable {
    var weekday: Int  // 0 = Monday
    var start: String  // "HH:MM"
    var end: String
    var location: String?
    var id: String { "\(weekday)-\(start)-\(end)" }

    static let weekdayNames = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    var label: String {
        "\(Self.weekdayNames[weekday].prefix(3)) \(start)–\(end)" + (location.map { " · \($0)" } ?? "")
    }
}

struct Course: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var professor: String?
    var description: String?
    var semester: String?
    var color: String?
    var schedule: [CourseMeeting]?
    var archived: Bool
    var canvasCourseId: Int64? = nil  // copied from Canvas
}

struct CourseInput: Codable, Sendable {
    var name: String
    var professor: String?
    var description: String?
    var semester: String?
    var schedule: [CourseMeeting] = []
    var archived: Bool = false
}

struct Assignment: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var courseId: Int
    var courseName: String?
    var title: String
    var description: String?
    var kind: String
    var dueAt: Date?
    var priority: Priority
    var completed: Bool
    var materials: [String]?
    var canvasAssignmentId: Int64? = nil  // copied from Canvas
    var isOverdue: Bool { !completed && (dueAt.map { $0 < .now } ?? false) }
}

struct AssignmentInput: Encodable, Sendable {
    var courseId: Int
    var title: String
    var description: String?
    var kind: String = "assignment"
    var dueAt: Date?
    var priority: Priority = .medium
    var completed: Bool = false
    var materials: [String] = []

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(courseId, forKey: .courseId)
        try c.encode(title, forKey: .title)
        try c.encode(description, forKey: .description)
        try c.encode(kind, forKey: .kind)
        try c.encode(dueAt, forKey: .dueAt)
        try c.encode(priority, forKey: .priority)
        try c.encode(completed, forKey: .completed)
        try c.encode(materials, forKey: .materials)
    }
    enum CodingKeys: String, CodingKey { case courseId, title, description, kind, dueAt, priority, completed, materials }
}

struct NoteSummary: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var courseId: Int?
    var courseName: String?
    var lecture: String?
    var tags: [String]?
    var preview: String
    var updatedAt: Date
}

struct Note: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var content: String
    var courseId: Int?
    var courseName: String?
    var lecture: String?
    var tags: [String]?
    var updatedAt: Date
}

struct NoteInput: Encodable, Sendable {
    var title: String
    var content: String
    var courseId: Int?
    var lecture: String?

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(title, forKey: .title)
        try c.encode(content, forKey: .content)
        try c.encode(courseId, forKey: .courseId)
        try c.encode(lecture, forKey: .lecture)
    }
    enum CodingKeys: String, CodingKey { case title, content, courseId, lecture }
}

// MARK: Habits & goals

struct HabitStats: Codable, Hashable, Sendable {
    var streakUnit: String
    var currentStreak: Int
    var longestStreak: Int
    var doneToday: Bool
    var todayValue: Double?
    var periodProgress: Int
    var completionRateWeek: Double
    var completionRateMonth: Double
    var totalCompletions: Int
}

struct Habit: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var description: String?
    var category: String?
    var frequency: String  // daily | weekly
    var targetPerPeriod: Int
    var targetValue: Double?
    var unit: String?
    var active: Bool
    var stats: HabitStats?
    var sessionStats: SessionStats?
}

/// Totals from recorded timer sessions (today / week / month in your time zone).
struct SessionStats: Codable, Hashable, Sendable {
    var sessions: Int
    var totalSeconds: Int
    var totalProgress: Double
    var averageSeconds: Int?
    var todaySeconds: Int
    var todayProgress: Double
    var weekSeconds: Int
    var weekProgress: Double
    var monthSeconds: Int
    var monthProgress: Double
    var lastSessionAt: Date?
}

/// One timed session on a habit. status: running | paused | stopped (waiting to be recorded) | completed.
struct HabitSession: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var habitId: Int
    var habitName: String?
    var status: String
    var startedAt: Date
    var endedAt: Date?
    var timerStartedAt: Date?
    var trackedSeconds: Int
    var durationSeconds: Int?
    var progress: Double?
    var unit: String?
    var note: String?
    var elapsedSeconds: Int

    var isRunning: Bool { status == "running" }
    var isOpen: Bool { status != "completed" }

    /// Worked time right now, from the stored timestamps (so it's right after a restart, and ticks locally).
    func elapsed(at now: Date = .now) -> Int {
        if let d = durationSeconds { return d }
        guard let t = timerStartedAt else { return trackedSeconds }
        return trackedSeconds + max(0, Int(now.timeIntervalSince(t)))
    }
}

struct ActiveHabitSession: Codable, Sendable { var session: HabitSession? }

struct SessionRecordInput: Encodable, Sendable {
    var durationSeconds: Int?
    var progress: Double?
    var note: String?
    var startedAt: Date?
    var addToToday = false

    enum CodingKeys: String, CodingKey { case durationSeconds, progress, note, startedAt, addToToday }

    func encode(to encoder: Encoder) throws {  // always send progress and note, so clearing them clears them
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encodeIfPresent(durationSeconds, forKey: .durationSeconds)
        try c.encode(progress, forKey: .progress)
        try c.encode(note, forKey: .note)
        try c.encodeIfPresent(startedAt, forKey: .startedAt)
        try c.encode(addToToday, forKey: .addToToday)
    }
}

struct SessionDay: Codable, Hashable, Sendable {
    var day: String
    var sessions: Int
    var seconds: Int
    var progress: Double
}

struct HabitInput: Codable, Sendable {
    var name: String
    var description: String?
    var category: String?
    var frequency: String = "daily"
    var targetPerPeriod: Int = 1
    var targetValue: Double?
    var unit: String?
    var active: Bool = true

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(name, forKey: .name)
        try c.encode(description, forKey: .description)
        try c.encode(category, forKey: .category)
        try c.encode(frequency, forKey: .frequency)
        try c.encode(targetPerPeriod, forKey: .targetPerPeriod)
        try c.encode(targetValue, forKey: .targetValue)
        try c.encode(unit, forKey: .unit)
        try c.encode(active, forKey: .active)
    }
}

struct HabitLog: Codable, Hashable, Sendable {
    var day: String  // yyyy-MM-dd
    var value: Double?
    var note: String?
    var done: Bool
}

struct HabitLogInput: Encodable, Sendable {
    var value: Double?
    var note: String?
}

struct DayCompletion: Codable, Hashable, Sendable {
    var day: String
    var completed: Int
    var total: Int
}

struct Goal: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var description: String?
    var targetDate: String?  // yyyy-MM-dd
    var progress: Double
    var completed: Bool
    var createdAt: Date? = nil

    enum Pace { case done, noDeadline, ahead, onTrack, behind, overdue }

    /// Compares progress with the time passed between creating the goal and its target date.
    var pace: Pace {
        if completed { return .done }
        guard let end = targetDate.flatMap(DayString.date) else { return .noDeadline }
        let endOfDay = AppTime.calendar.date(byAdding: .day, value: 1, to: end) ?? end
        if Date.now >= endOfDay { return .overdue }
        guard let start = createdAt, endOfDay > start else { return .onTrack }
        let expected = Date.now.timeIntervalSince(start) / endOfDay.timeIntervalSince(start)
        if progress >= expected + 0.1 { return .ahead }
        return progress + 0.1 < expected ? .behind : .onTrack
    }
}

struct GoalInput: Encodable, Sendable {
    var title: String
    var description: String?
    var targetDate: String?
    var progress: Double = 0
    var completed: Bool = false

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(title, forKey: .title)
        try c.encode(description, forKey: .description)
        try c.encode(targetDate, forKey: .targetDate)
        try c.encode(progress, forKey: .progress)
        try c.encode(completed, forKey: .completed)
    }
    enum CodingKeys: String, CodingKey { case title, description, targetDate, progress, completed }
}

// MARK: Dashboard

struct FreeSlot: Codable, Hashable, Sendable {
    var startAt: String
    var endAt: String
    var minutes: Int
}

struct TaskCounts: Codable, Hashable, Sendable {
    var open: Int
    var overdue: Int
    var dueToday: Int
    var completedThisWeek: Int
}

struct HabitToday: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var frequency: String
    var targetPerPeriod: Int
    var targetValue: Double?
    var unit: String?
    var stats: HabitStats

    var asHabit: Habit {
        Habit(id: id, name: name, frequency: frequency, targetPerPeriod: targetPerPeriod, targetValue: targetValue,
              unit: unit, active: true, stats: stats)
    }
}

struct TodaySummary: Codable, Sendable {
    var date: String
    var timezone: String
    var schedule: [ScheduleItem]
    var freeSlots: [FreeSlot]
    var taskCounts: TaskCounts
    var attention: [TaskItem]
    var assignments: [Assignment]
    var habits: [HabitToday]
}

/// GET /dashboard: everything the Dashboard shows, in one response. Never contains academic information
/// (classes and Canvas items arrive as anonymous "Busy" blocks; course tasks are left out).
struct DashboardData: Codable, Sendable {
    var date: String
    var timezone: String
    var generatedAt: Date
    var schedule: [ScheduleItem]
    var freeSlots: [FreeSlot]
    var taskCounts: DashboardTaskCounts
    var priorities: [PriorityItem]
    var nextAction: NextAction?
    var tomorrow: TomorrowPreview
    var habits: [HabitToday]
    var habitWeeks: [HabitWeek]
    var goals: [GoalBrief]
    var week: DashboardWeek
    var focusToday: FocusToday
    var timeToday: TimeBreakdown
    var insights: InsightSet
    var agentActivity: [AgentActivity]
}

/// Dashboard insights. source "ai" = the local model's (made morning/evening or on Refresh, cached);
/// "rules" = computed from your data. Each item says why. kind: positive | attention | suggestion
struct InsightSet: Codable, Sendable {
    var source: String
    var generatedAt: Date?
    var slot: String?
    var model: String?
    var items: [Insight]
    var note: String?
}

struct Insight: Codable, Sendable, Hashable {
    var text: String
    var why: String
    var kind: String
    var show: String?
    /// Cards or a chart under the insight (OpenUI tree built by the backend from live data).
    var ui: OpenUINode?
}

/// One of the Agent's latest journal entries (academic ones are never sent to the Dashboard).
struct AgentActivity: Codable, Identifiable, Sendable {
    var id: Int
    var at: Date
    var category: String
    var action: String
    var status: String
    var outcome: String?
}

/// A task in Today's priorities with its one reason. kind: in_progress | overdue | due_today | due_soon | high | overlooked
struct PriorityItem: Codable, Identifiable, Sendable {
    var task: TaskItem
    var kind: String
    var reason: String
    var id: Int { task.id }
}

/// The task to do next (same rules as the To-Do List's "What next"); `tip` names a real free gap today that fits it.
struct NextAction: Codable, Hashable, Sendable {
    var taskId: Int
    var title: String
    var reason: String
    var tip: String?
}

/// Tomorrow at a glance (classes count only as anonymous "Busy").
struct TomorrowPreview: Codable, Hashable, Sendable {
    var date: String
    var events: Int
    var firstEventTitle: String?
    var firstEventAt: Date?
    var tasksDue: Int
}

/// One habit's week: streak (and whether it's at risk), this week's progress, 4-week consistency (nil = too new),
/// recorded timer time this week.
struct HabitWeek: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var frequency: String
    var streak: Int
    var streakUnit: String
    var doneToday: Bool
    var atRisk: Bool
    var risk: String?
    var weekDone: Int
    var weekTarget: Int
    var rate4w: Double?
    var ratePrev4w: Double?
    var weekSeconds: Int
    var weekSessions: Int
    var weekDays: [String]   // 7 days from the week start: done | missed | today | future
}

struct GoalBrief: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var percent: Int
    var targetDate: String?
    var daysLeft: Int?
    var behind: Bool
}

/// Real recorded time today: finished task-timer stretches + recorded habit sessions. A running timer is reported
/// but not counted until it stops.
struct FocusToday: Codable, Hashable, Sendable {
    var taskSeconds: Int
    var habitSeconds: Int
    var totalSeconds: Int
    var timerRunning: Bool
    var runningTitle: String?
}

struct DashboardTaskCounts: Codable, Hashable, Sendable {
    var open: Int
    var overdue: Int
    var dueToday: Int
    var completedToday: Int
    var completedThisWeek: Int
}

struct DashboardWeek: Codable, Sendable {
    var start: String
    var end: String
    var days: [DayStat]
    var tasksCompleted: Int
    var tasksCreated: Int
    var previousWeekTasksCompleted: Int
}

/// Backend date-only strings ("2026-11-26") <-> Date, using the Mac's calendar.
enum DayString {
    static func from(_ date: Date) -> String {
        let c = AppTime.calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year!, c.month!, c.day!)
    }

    static func date(_ s: String) -> Date? {
        let p = s.split(separator: "-").compactMap { Int($0) }
        guard p.count == 3 else { return nil }
        return AppTime.calendar.date(from: DateComponents(year: p[0], month: p[1], day: p[2]))
    }
}

// MARK: Notifications & analytics

struct AppNotification: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var kind: String
    var title: String
    var body: String?
    var link: String?
    var read: Bool
    var createdAt: Date
}

struct NotificationSettings: Codable, Equatable, Sendable {
    var assignments: Bool
    var assignmentHoursBefore: Int
    var overdueTasks: Bool
    var events: Bool
    var eventMinutesBefore: Int
    var habits: Bool
    var habitReminderTime: String
    var dailyPlan: Bool
    var dailyPlanTime: String
}

struct DayStat: Codable, Hashable, Sendable {
    var day: String
    var tasksCompleted: Int
    var habitsDone: Int
    var habitsTotal: Int
    var scheduledMinutes: Int
}

struct WeekReport: Codable, Sendable {
    var start: String
    var end: String
    var days: [DayStat]
    var minutesByCategory: [String: Int]
    var tasksCompleted: Int
    var tasksCreated: Int
    var tasksOverdueNow: Int
    var assignmentsCompleted: Int
    var habitCompletionRate: Double
    var bestHabit: String?
    var habitToFocusOn: String?
    var previousWeekTasksCompleted: Int
}


struct TimeSlice: Codable, Sendable, Hashable { var label: String; var minutes: Int; var kind: String }

struct DaySlice: Codable, Sendable, Hashable { var day: String; var label: String; var minutes: Int }

struct TimeBreakdown: Codable, Sendable {
    var period: String
    var totalMinutes: Int
    var busyMinutes: Int
    var freeMinutes: Int
    var slices: [TimeSlice]
    var byDay: [DaySlice]?
}

/// GET /dashboard/productivity?days=7|30|90. Days before history tracking started: focus `tracked == false`,
/// tasks `due`/`carriedOver` nil (unknown, not zero). Never academic.
struct Productivity: Codable, Sendable {
    var days: Int
    var start: String
    var end: String
    var trackingSince: String
    var focus: [FocusDay]
    var focusTotalSeconds: Int
    var focusTrackedDays: Int
    var focusPreviousSeconds: Int?
    var tasks: [TaskDay]
    var tasksCompleted: Int
    var tasksCreated: Int
    var tasksCompletedPrevious: Int
    var snapshotDays: Int
    var tasksDue: Int
    var tasksCarriedOver: Int
    var onTimeRate: Double?
    var time: TimeBreakdown
    var workload: [WorkloadDay]
}

struct FocusDay: Codable, Hashable, Sendable {
    var day: String
    var taskSeconds: Int
    var habitSeconds: Int
    var totalSeconds: Int
    var tracked: Bool
}

struct TaskDay: Codable, Hashable, Sendable {
    var day: String
    var completed: Int
    var created: Int
    var due: Int?
    var carriedOver: Int?
}

struct WorkloadDay: Codable, Hashable, Sendable {
    var day: String
    var busyMinutes: Int
    var events: Int
    var tasksDue: Int
}
