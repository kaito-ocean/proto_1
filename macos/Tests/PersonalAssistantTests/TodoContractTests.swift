import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures come from the real backend (scratchpad todo_fixtures.py → /api/tasks/*).
@Test func decodesTodoTasksAndProjects() throws {
    let tasks = try fixture("todo_tasks", as: [TaskItem].self)
    let hw = try #require(tasks.first { $0.title == "Finance homework" })
    #expect(hw.project?.name == "University" && hw.project?.color == "purple" && hw.tags == ["finance"])
    #expect(hw.steps.count == 2 && hw.stepsDone == 1 && hw.repeat == "weekly" && hw.remindMinutes == 30)
    #expect(RepeatRule.label(hw.repeat, every: hw.repeatEvery) == "Every week")
    #expect(tasks.contains { $0.title == "Buy milk" && $0.projectId == nil && $0.steps.isEmpty })
    let projects = try fixture("todo_projects", as: [TodoProject].self)
    #expect(projects.first?.name == "University" && projects.first?.openCount == 1 && projects.first?.symbol == "graduationcap")
    let ov = try fixture("todo_overview", as: TaskOverview.self)
    #expect(ov.counts["all"] == 2 && ov.counts["inbox"] == 1 && ov.greeting.hasPrefix("Good"))
}

@Test func decodesTodoHelpers() throws {
    let p = try fixture("todo_parse", as: ParsedTask.self)
    #expect(p.title == "Essay" && p.priority == .high && p.repeat == "weekly" && p.dueAt != nil)
    let plan = try fixture("todo_plan", as: DayPlan.self)
    #expect(plan.blocks.count == 2 && plan.blocks[0].endAt > plan.blocks[0].startAt && !plan.summary.isEmpty)
    let next = try fixture("todo_next", as: NextSuggestion.self)
    #expect(next.taskId != nil && !next.reason.isEmpty)
    #expect(try fixture("todo_delete", as: RestoreRef.self).restoreId > 0)
    #expect(try fixture("todo_priority", as: PrioritySuggestion.self).priority == .urgent)
    #expect(try fixture("todo_steps", as: StepSuggestions.self).steps == ["Outline", "Draft"])
}

@Test func priorityLabelsAndDueText() {
    #expect(Priority.medium.label == "Normal" && Priority.urgent.label == "Urgent")
    var t = TaskItem(id: 1, title: "x", description: nil, dueAt: AppTime.calendar.startOfDay(for: .now), priority: .medium,
                     category: nil, status: .notStarted, estimatedMinutes: nil, courseId: nil, createdAt: .now,
                     updatedAt: .now, completedAt: nil, isOverdue: false)
    t.dueHasTime = false
    #expect(t.dueLabel == "Today")
}
