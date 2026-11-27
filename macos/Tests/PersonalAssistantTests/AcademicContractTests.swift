import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures come from the real backend (fake Canvas, fake models) — see the academic tests in the backend.
@Test func decodesAcademicOverviewAndPlan() throws {
    let o = try fixture("academic_overview", as: AcadOverview.self)
    #expect(!o.status.activeCourses.isEmpty && !o.priorities.isEmpty && o.flashcards.cards == 1)
    let p = try fixture("academic_plan", as: AcadPlan.self)
    #expect(!p.window.isEmpty)
}

@Test func decodesAcademicMaterialsLecturesCards() throws {
    let d = try fixture("academic_documents", as: [AcadDocument].self)
    #expect(d.contains { $0.title == "Week5" && $0.category == "slides" })
    let l = try fixture("academic_lectures", as: [AcadLecture].self)
    #expect(l.first?.status == "done" && l.first?.summary?.contains("Bonds") == true)
    let c = try fixture("academic_due", as: AcadDue.self)
    #expect(c.cards.first?.choices == ["a", "b"] && c.stats.cards == 1)
}

@Test func decodesAcademicGradesAndSettings() throws {
    let g = try fixture("academic_grades", as: AcadGrades.self)
    #expect(!g.courses.isEmpty && !g.gpa.note.isEmpty)
    let s = try fixture("academic_settings", as: AcadSettings.self)
    #expect(s.sessionMinutes == 50 && s.reminderDays == [7, 3, 1, 0] && s.whisperModel == "small")
    let r = try fixture("academic_required", as: AcadRequired.self)
    #expect(r.verdict != nil || r.needInformation != nil)
}
