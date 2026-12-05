import Testing
@testable import PersonalAssistant

/// Chat checklist ticks are saved under this key, so it must be the same on every launch (Swift's hashValue isn't).
/// (The numbers below are what event colours have always used, so they must never change either.)
@Test func stableHashIsFixed() {
    #expect("".stableHash == 1469598103934665603)
    #expect("a".stableHash == 4953267810257967366)
    #expect("Packing|Shoes".stableHash == "Packing|Shoes".stableHash)
    #expect("Packing|Shoes".stableHash != "Packing|Towel".stableHash)
}
