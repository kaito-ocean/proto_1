import Foundation

// Academic Intelligence System (GET/POST /api/academic/...). Field names arrive in snake_case.

struct AcadWorkRow: Codable, Sendable, Hashable, Identifiable {
    var assignmentId: Int
    var course: String?
    var title: String
    var type: String?
    var due: String?
    var progress: String?
    var id: Int { assignmentId }
}

struct AcadSessionRow: Codable, Sendable, Hashable, Identifiable {
    var sessionId: Int
    var title: String
    var status: String
    var when: String
    var why: String?
    var id: Int { sessionId }
}

struct AcadStatus: Codable, Sendable {
    var activeCourses: [String]
    var dueNext7Days: Int
    var overdue: [AcadWorkRow]
    var examsNext3Weeks: [AcadWorkRow]
    var flashcardsDue: Int
    var studyHoursThisWeek: Double
    var plannedStudySessions: Int
}

struct AcadDay: Codable, Sendable {
    var date: String
    var schedule: [String]
    var deadlines: [AcadWorkRow]
    var studySessions: [AcadSessionRow]
}

struct AcadRisk: Codable, Sendable, Hashable {
    var risk: String
    var evidence: [String]
    var severity: String
}

struct AcadRisks: Codable, Sendable {
    var risks: [AcadRisk]
    var fallingBehind: String
    var coverage: String
}

struct AcadPriority: Codable, Sendable, Hashable, Identifiable {
    var assignmentId: Int
    var title: String
    var course: String?
    var due: String?
    var score: Double
    var group: String
    var why: String
    var id: Int { assignmentId }
}

struct AcadJob: Codable, Sendable, Hashable {
    var kind: String
    var status: String
    var progress: Double
    var message: String?
}

struct DeckStats: Codable, Sendable {
    var cards: Int
    var dueNow: Int
    var mastered: Int
    var new: Int
    var reviewsLast30Days: Int
    var accuracyLast30Days: Int?
}

struct AcadOverview: Codable, Sendable {
    var status: AcadStatus
    var today: AcadDay
    var risks: AcadRisks
    var priorities: [AcadPriority]
    var jobs: [AcadJob]
    var flashcards: DeckStats
}

struct AcadShortfall: Codable, Sendable, Hashable {
    var title: String
    var course: String?
    var due: String?
    var hoursShort: Double
}

struct AcadPlan: Codable, Sendable {
    var planId: String?
    var window: String
    var shortfalls: [AcadShortfall]
    var sessions: [AcadSessionRow]
}

struct AcadScheduled: Codable, Sendable {
    var addedToCalendar: [AcadSessionRow]
    var skippedPast: [String]
    var calendar: String
}

struct AcadDocument: Codable, Sendable, Hashable, Identifiable {
    var documentId: Int
    var title: String
    var filename: String
    var category: String
    var course: String?
    var status: String
    var pages: Int?
    var version: Int?
    var source: String?
    var uploaded: String?
    var error: String?
    var courseId: Int?
    var mime: String?
    var hasFile: Bool?
    var id: Int { documentId }
    var isPDF: Bool { mime == "application/pdf" || filename.lowercased().hasSuffix(".pdf") }
}

struct AcadDocumentText: Codable, Sendable { var documentId: Int; var title: String; var text: String }

struct GradePoint: Codable, Sendable, Hashable {
    var title: String
    var date: Date
    var dateSource: String
    var percent: Double
    var runningPercent: Double
}

struct CourseGradeHistory: Codable, Sendable, Identifiable {
    var courseId: Int
    var course: String
    var points: [GradePoint]
    var id: Int { courseId }
}

struct GradeHistory: Codable, Sendable { var courses: [CourseGradeHistory]; var note: String }

struct AcadLecture: Codable, Sendable, Hashable, Identifiable {
    var lectureId: Int
    var title: String
    var recordedOn: String?
    var length: String?
    var status: String
    var progressPercent: Int
    var error: String?
    var summary: String?
    var courseId: Int?
    var hasAudio: Bool?
    var documentId: Int?
    var id: Int { lectureId }
}

struct AcadCard: Codable, Sendable, Hashable, Identifiable {
    var cardId: Int
    var deck: String
    var kind: String
    var front: String
    var back: String?
    var choices: [String]?
    var source: String?
    var id: Int { cardId }
}

struct AcadDue: Codable, Sendable {
    var cards: [AcadCard]
    var stats: DeckStats
}

struct AcadCategory: Codable, Sendable, Hashable {
    var category: String
    var weight: Double
    var percent: Double?
    var source: String
    var confirmed: Bool
}

struct AcadCanvasScore: Codable, Sendable, Hashable { var percent: Double; var grade: String? }

struct AcadCourseGrade: Codable, Sendable, Identifiable {
    var course: String
    var courseId: Int
    var method: String?
    var currentPercent: Double?
    var currentLetter: String?
    var pointsPercent: Double?
    var canvasCurrentScore: AcadCanvasScore?
    var categories: [AcadCategory]?
    var warning: String?
    var note: String?
    var id: Int { courseId }
}

struct AcadGpaRow: Codable, Sendable, Hashable { var course: String; var credits: Double; var letter: String; var basis: String }
struct AcadSemester: Codable, Sendable { var courses: [AcadGpaRow]; var projectedGpa: Double? }
struct AcadGpa: Codable, Sendable {
    var thisSemester: AcadSemester
    var projectedCumulativeGpa: Double?
    var leftOut: [String]
    var note: String
}

struct AcadGrades: Codable, Sendable {
    var courses: [AcadCourseGrade]
    var gpa: AcadGpa
}

struct AcadRequired: Codable, Sendable {
    var needInformation: String?
    var verdict: String?
    var neededPercent: Double?
    var formula: String?
    var assumptions: [String]?
    var target: String?
    var on: String?
}

struct AcadWeights: Codable, Sendable, Equatable {
    var deadline: Double
    var weight: Double
    var effort: Double
    var difficulty: Double
    var progress: Double
    var course: Double
}

struct AcadSettings: Codable, Sendable, Equatable {
    var weights: AcadWeights
    var sessionMinutes: Int
    var breakMinutes: Int
    var minSessionMinutes: Int
    var maxStudyHoursPerDay: Double
    var planDays: Int
    var reminderDays: [Int]
    var remindAssignments: Bool
    var remindExams: Bool
    var remindMilestones: Bool
    var remindFlashcards: Bool
    var weeklyReport: Bool
    var monthlyReport: Bool
    var embedModel: String
    var whisperModel: String
    var whisperDevice: String
}
