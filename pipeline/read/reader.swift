// Read parts of a medical document with Apple's on-device model (FoundationModels) and print what they say, as "a reading":
// {"available", "reason", "chunks": [{"ok": true, "doc": {...}, "proposals": [...]} or {"ok": false, "error": "..."}]}.
// With "answer" in the input, the parts are a person's own words in answer to a question about their health, and each part comes back
// as {"ok": true, "proposals": [...]}: no "doc", and the proposals are of the kinds a person tells, read with the fields of the
// section the answer names by "id". The id "paste" reads each part once for every section, and a part's "missed" lists the sections
// that could not be read for it. The goals section is never read here: readers.py reads it by rules.
// Each part gets its own session; an error on one part (a guardrail refusal, a part too long for the context) is reported for that
// part and the next one is read. readers.py builds and runs this; nothing here writes a file.
// Build:  swiftc -O -parse-as-library reader.swift -o .build/reader
// Run:    .build/reader --check                      prints {"available": bool, "reason": str|null}
//         echo '{"chunks": ["..."]}' | .build/reader  prints a reading
//         echo '{"chunks": ["..."], "answer": {"id": "conditions", "section": "Conditions", "question": "..."}}' | .build/reader
import Foundation
import FoundationModels

@Generable struct Proposal {
    @Guide(description: "medication, condition, procedure, vital, order, finding, recommendation or note",
           .anyOf(["medication", "condition", "procedure", "vital", "order", "finding", "recommendation", "note"])) var kind: String
    var name: String?; var dose: String?; var howOften: String?; var start: String?; var stop: String?
    var status: String?; var since: String?; var date: String?; var by: String?; var place: String?; var test: String?
    var systolic: Int?; var diastolic: Int?; var pulse: Int?; var tempC: Double?; var weightKg: Double?; var heightCm: Double?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}

@Generable struct Reading {
    @Guide(description: "clinical note, prescription, imaging report, procedure report, lab report or other") var kind: String
    var date: String?; var issuer: String?; var author: String?; var title: String?
    var proposals: [Proposal]
}

let instructions = """
You read a part of a person's own medical document, written in Spanish or English, and list what it states, for that person's record.
Take only what the text states: never add, guess or complete anything. Write every date as YYYY-MM-DD. \
Dates in these documents are written day first (DD/MM/YYYY): 06/07/2024 is 6 July 2024, written 2024-07-06.
Make one proposal for each medicine (medication), condition or diagnosis (condition), procedure or surgery (procedure), \
vital-sign reading such as blood pressure, pulse, temperature, weight or height (vital), and test or study ordered (order).
A condition is a disease or diagnosis the text says the person has: in a diagnosis, an impression or the person's history. \
What a study saw in an organ or a part of the body, normal or not, is a finding, never a condition.
A procedure is a surgery or procedure done to the person; an imaging study is not one. A plan, advice, something to keep doing, \
or results still pending is a recommendation or a note, never a procedure.
A medication, condition or procedure has its name in name, and an order its test in test. \
A vital has its numbers in its own fields: blood pressure (TA) in systolic and diastolic, heart rate (FC) in pulse, \
weight (Peso, Kg) in weightKg, height (Talla) in heightCm, temperature in tempC. Make a vital for each such reading, \
also for one written inside another line, and fill only the fields the text gives a number for. \
FR is the breathing rate, never the pulse: it and an oxygen saturation (SpO2, SatO2) are findings.
Everything else the text states goes in as a finding, a recommendation or a note: its quote says what it is.
Every proposal has a quote: a short run of the text's own words that shows it, copied exactly as written, with its accents, \
abbreviations, typos and spacing; never corrected, never put in quotation marks, and never words joined from different places.
Keep the names, doses and words in the language of the text.
The document's kind is exactly one of: clinical note, prescription, imaging report, procedure report, lab report, other \
(a consultation is a clinical note). Its author is the person who signs it. Its issuer is the institution's own name, \
and only when the text names one; otherwise leave the issuer out. Leave out any field the text doesn't give.
"""

// ---------------------------------------------------------------- what a person says in answer to a question
// One small struct for each section of the guided flow. The model fills none of the fields of a struct that holds every kind's (29
// optional fields came back empty for every proposal, and a page of text never finished), so each section is read with its own
// fields, plus a title and a date for something that happened (an event). A pasted text is read once for each section.
@Generable struct FactSaid {
    @Guide(description: "fact, or event for something that happened", .anyOf(["fact", "event"])) var kind: String
    @Guide(description: "for a fact, exactly one of: name, birth_date, sex, height_cm, blood_type, drug_allergies, other_allergies, tobacco, alcohol, location, family_history") var key: String?
    var value: String?; var title: String?; var date: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}
@Generable struct ConditionSaid {
    @Guide(description: "condition, or event for something that happened", .anyOf(["condition", "event"])) var kind: String
    var name: String?; var status: String?; var since: String?; var basis: String?; var treatedWith: String?; var title: String?; var date: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}
@Generable struct MedicationSaid {
    @Guide(description: "medication, or event for something that happened", .anyOf(["medication", "event"])) var kind: String
    var name: String?; var dose: String?; var howOften: String?; var start: String?; var stop: String?; var still: String?
    var whyStopped: String?; var by: String?; var changed: String?; var title: String?; var date: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}
@Generable struct ProcedureSaid {
    @Guide(description: "procedure, or event for something that happened", .anyOf(["procedure", "event"])) var kind: String
    var name: String?; var date: String?; var place: String?; var by: String?; var why: String?; var title: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}
@Generable struct SymptomSaid {
    @Guide(description: "symptom, or event for something that happened", .anyOf(["symptom", "event"])) var kind: String
    var area: String?; var item: String?; var howLong: String?; var betterWorse: String?; var title: String?; var date: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}
@Generable struct EffectSaid {
    @Guide(description: "effect, or event for something that happened", .anyOf(["effect", "event"])) var kind: String
    var treatment: String?; var area: String?; var effect: String?; var note: String?; var title: String?; var date: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}
@Generable struct CarerSaid {
    @Guide(description: "careTeam, or event for something that happened", .anyOf(["careTeam", "event"])) var kind: String
    var name: String?; var role: String?; var place: String?; var title: String?; var date: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}
@Generable struct Facts { var proposals: [FactSaid] }
@Generable struct Conditions { var proposals: [ConditionSaid] }
@Generable struct Medications { var proposals: [MedicationSaid] }
@Generable struct Procedures { var proposals: [ProcedureSaid] }
@Generable struct Symptoms { var proposals: [SymptomSaid] }
@Generable struct Effects { var proposals: [EffectSaid] }
@Generable struct Carers { var proposals: [CarerSaid] }

// Short, and worded as the document reader's are: with longer instructions, or ones that say the text is what a person wrote about
// their health, the model refuses most sections outright ("The model refused to answer", at once). Measured on short answers in
// Spanish for every section.
let answerInstructions = """
You read a part of a person's own medical document, written in Spanish or English, and list what it states, for that person's record.
Take only what the text states: never add, guess or complete anything. Give a date only as written: YYYY, YYYY-MM or YYYY-MM-DD.
Every proposal has a quote: a short run of the text's own words that shows it, copied exactly as written.
Keep the names and words in the language of the text.

"""

// what each section lists; the section's id is answers.py's
let sectionRules: [String: String] = [
    "about": "List each fact about the person (kind fact): key is exactly one of name, birth_date, sex, height_cm, blood_type, drug_allergies, other_allergies, tobacco, alcohol, location, family_history, and value is what the text says for it. List nothing else, except something that happened to them, such as a move or a hospital stay (kind event): its title and its date.",
    "conditions": "List each disease or diagnosis the person has, had or suspects (kind condition): its name; status, one of active, being looked into, past; since, when it began or was diagnosed; basis, diagnosed when a doctor diagnosed it and suspected when it is the person's own suspicion; treatedWith, the treatment. One proposal for each condition. List no medicines, symptoms or surgeries.",
    "medicines": "List each medicine the person takes or took (kind medication): name, the medicine alone; dose, as written (850, 50 mg); howOften; start, when they began; stop, when they stopped; still, yes when they take it now and no when they stopped; whyStopped; by, who prescribed it. changed is the date of a change of dose the person says happened (\"lo subieron a 20 en marzo de 2025\" has dose 20 and changed 2025-03). One proposal for each medicine. List no diseases or symptoms.",
    "procedures": "List each surgery or procedure the person had (kind procedure): name; date; place, where it was done; by, who did it; why. One proposal for each. List no medicines or diseases.",
    "symptoms": "List each thing the person notices or that bothers them (kind symptom): area, the part of their life or body in one or two words (such as sueño, energía, digestión, ánimo, dolor); item, the one thing they notice; howLong, since when or for how long; betterWorse, what makes it better or worse. One proposal for each thing noticed. List no diseases or medicines.",
    "effects": "List what each medicine did for the person (kind effect): treatment, the medicine; area, the part of their life or body it changed in one or two words (such as sueño, energía, ánimo); effect, one of better, worse, mixed, none, unclear; note, what they say about it. One proposal for each medicine and area. List nothing else.",
    "care_team": "List each person or place that looks after the person's health (kind careTeam): name; role, what they are or do; place, where they work. One proposal for each. List nothing else.",
]
// goals is not here: what a person wants from their doctors is read by rules (readers.py), since the model refuses it
let sectionOrder = ["about", "conditions", "medicines", "procedures", "symptoms", "effects", "care_team"]

struct NoSuchSection: LocalizedError {
    var id: String
    var errorDescription: String? { "The reader doesn't know the section '\(id)'." }
}

func row(_ kind: String, _ quote: String, _ fields: [(String, String?)]) -> [String: Any] {
    var d: [String: Any] = ["kind": kind, "quote": bare(quote)]
    for (k, v) in fields {
        guard let v = v?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty, v.lowercased() != "null" else { continue }
        d[k] = v
    }
    return d
}

/// One answer from the model in the type given, within the time a part gets: tried once more in a new session when it stalls.
func ask<T: Generable & Sendable>(_ model: SystemLanguageModel, _ instructions: String, _ prompt: String, _ type: T.Type) async throws -> T {
    for _ in 1...2 {
        let session = LanguageModelSession(model: model, instructions: instructions)
        do { return try await withDeadline(perTry) { try await session.respond(to: prompt, generating: type).content } }
        catch is TookTooLong { continue }
    }
    throw TookTooLong()
}

/// What one part of an answer says for one section, as proposals under the reader's own names.
func told(_ model: SystemLanguageModel, _ id: String, _ prompt: String) async throws -> [[String: Any]] {
    guard let rules = sectionRules[id] else { throw NoSuchSection(id: id) }
    let ins = answerInstructions + rules
    switch id {
    case "about": return try await ask(model, ins, prompt, Facts.self).proposals.map { row($0.kind, $0.quote, [("key", $0.key), ("value", $0.value), ("title", $0.title), ("date", $0.date)]) }
    case "conditions": return try await ask(model, ins, prompt, Conditions.self).proposals.map { row($0.kind, $0.quote, [("name", $0.name), ("status", $0.status), ("since", $0.since), ("basis", $0.basis), ("treatedWith", $0.treatedWith), ("title", $0.title), ("date", $0.date)]) }
    case "medicines": return try await ask(model, ins, prompt, Medications.self).proposals.map { row($0.kind, $0.quote, [("name", $0.name), ("dose", $0.dose), ("howOften", $0.howOften), ("start", $0.start), ("stop", $0.stop), ("still", $0.still), ("whyStopped", $0.whyStopped), ("by", $0.by), ("changed", $0.changed), ("title", $0.title), ("date", $0.date)]) }
    case "procedures": return try await ask(model, ins, prompt, Procedures.self).proposals.map { row($0.kind, $0.quote, [("name", $0.name), ("date", $0.date), ("place", $0.place), ("by", $0.by), ("why", $0.why), ("title", $0.title)]) }
    case "symptoms": return try await ask(model, ins, prompt, Symptoms.self).proposals.map { row($0.kind, $0.quote, [("area", $0.area), ("item", $0.item), ("howLong", $0.howLong), ("betterWorse", $0.betterWorse), ("title", $0.title), ("date", $0.date)]) }
    case "effects": return try await ask(model, ins, prompt, Effects.self).proposals.map { row($0.kind, $0.quote, [("treatment", $0.treatment), ("area", $0.area), ("effect", $0.effect), ("note", $0.note), ("title", $0.title), ("date", $0.date)]) }
    case "care_team": return try await ask(model, ins, prompt, Carers.self).proposals.map { row($0.kind, $0.quote, [("name", $0.name), ("role", $0.role), ("place", $0.place), ("title", $0.title), ("date", $0.date)]) }
    default: throw NoSuchSection(id: id)
    }
}

func out(_ value: Any) {
    let data = try! JSONSerialization.data(withJSONObject: value, options: [.withoutEscapingSlashes])
    FileHandle.standardOutput.write(data); FileHandle.standardOutput.write("\n".data(using: .utf8)!)
}

func orNull(_ v: Any?) -> Any { v ?? NSNull() }

// The values a vital sign can have. The model gives 0 for a number the text didn't give, and now and then puts a number in the wrong
// field (a breathing rate of 22 as the pulse, or as the temperature): a value outside its range is left out, as one not given.
let ranges: [String: ClosedRange<Double>] = ["systolic": 50...300, "diastolic": 20...200, "pulse": 25...250, "tempC": 30...45,
                                             "weightKg": 1...400, "heightCm": 30...250]

/// The quote without the quotation marks or the ellipsis the model sometimes puts around it ("‘…words.’"): they are not the text's.
func bare(_ quote: String) -> String {
    let marks = CharacterSet(charactersIn: "\"'‘’“”«»…").union(.whitespacesAndNewlines)
    var q = quote.trimmingCharacters(in: marks)
    while q.hasPrefix("...") || q.hasSuffix("...") {
        if q.hasPrefix("...") { q.removeFirst(3) }
        if q.hasSuffix("...") { q.removeLast(3) }
        q = q.trimmingCharacters(in: marks)
    }
    return q
}

func proposal(_ p: Proposal) -> [String: Any] {
    var d: [String: Any] = ["kind": p.kind, "quote": bare(p.quote)]
    let fields: [(String, Any?)] = [("name", p.name), ("dose", p.dose), ("howOften", p.howOften), ("start", p.start), ("stop", p.stop),
        ("status", p.status), ("since", p.since), ("date", p.date), ("by", p.by), ("place", p.place), ("test", p.test),
        ("systolic", p.systolic), ("diastolic", p.diastolic), ("pulse", p.pulse), ("tempC", p.tempC), ("weightKg", p.weightKg),
        ("heightCm", p.heightCm)]
    for (k, v) in fields {
        guard let v else { continue }
        if let r = ranges[k], let n = v as? NSNumber, !r.contains(n.doubleValue) { continue }
        d[k] = v
    }
    return d
}

// The model now and then stops producing output partway through a part (about one run in eight on a one-page note, which
// otherwise takes 4 to 9 s; a full 3,000-character part takes about 22 s). So a part that takes longer than this is read once more
// in a new session, and after a second time it is reported as an error and the next part is read. Two tries fit in the 120 s a part
// that readers.py allows.
let perTry: Double = 55

struct TookTooLong: LocalizedError {
    var errorDescription: String? { "Reading this part took longer than \(Int(perTry)) seconds, twice." }
}

final class Once: @unchecked Sendable {
    private let lock = NSLock(); private var done = false
    func take() -> Bool { lock.lock(); defer { lock.unlock() }; if done { return false }; done = true; return true }
}

/// The work's answer, or TookTooLong after `seconds`. The work is cancelled then, and not waited for.
func withDeadline<T: Sendable>(_ seconds: Double, _ work: @escaping @Sendable () async throws -> T) async throws -> T {
    try await withCheckedThrowingContinuation { cont in
        let once = Once()
        let task = Task {
            do { let v = try await work(); if once.take() { cont.resume(returning: v) } }
            catch { if once.take() { cont.resume(throwing: error) } }
        }
        Task {
            try? await Task.sleep(for: .seconds(seconds))
            if once.take() { task.cancel(); cont.resume(throwing: TookTooLong()) }
        }
    }
}

@main struct Reader {
    static func main() async {
        let model = SystemLanguageModel(guardrails: .permissiveContentTransformations)
        var reason: String? = nil
        if case .unavailable(let why) = model.availability { reason = String(describing: why) }
        if CommandLine.arguments.contains("--check") { out(["available": reason == nil, "reason": orNull(reason)]); return }
        guard reason == nil else { out(["available": false, "reason": orNull(reason), "chunks": []]); return }

        let input = FileHandle.standardInput.readDataToEndOfFile()
        guard let obj = try? JSONSerialization.jsonObject(with: input) as? [String: Any], let parts = obj["chunks"] as? [String] else {
            FileHandle.standardError.write("reader: expected {\"chunks\": [...]} on stdin\n".data(using: .utf8)!); exit(2)
        }
        var chunks: [[String: Any]] = []
        // a person's answer: the section says which fields it is read with. The question they were asked is not put to the model: with
        // "What health conditions have you been diagnosed with?" before the text it took the question as its own to answer, and
        // refused, every time. The text goes in as a document's does
        var asked: (ids: [String], lead: String)? = nil
        if let a = obj["answer"] as? [String: Any] {
            let id = a["id"] as? String ?? ""
            asked = (id == "paste" ? sectionOrder : [id], "Text:\n")
        }
        for part in parts {
            do {
                if let asked {
                    var proposals: [[String: Any]] = [], missed: [String] = [], why: Error? = nil
                    for id in asked.ids {
                        do {
                            // of a pasted text, things that happened are taken once, from the first reading, not once for every section
                            proposals += try await told(model, id, asked.lead + part).filter { asked.ids.count == 1 || id == asked.ids[0] || ($0["kind"] as? String) != "event" }
                        }
                        catch { missed.append(id); why = error }
                    }
                    if let why, missed.count == asked.ids.count { throw why }     // nothing of this part was read
                    chunks.append(["ok": true, "proposals": proposals, "missed": missed])
                    continue
                }
                var answer: Reading? = nil
                for _ in 1...2 where answer == nil {
                    let session = LanguageModelSession(model: model, instructions: instructions)
                    do { answer = try await withDeadline(perTry) { try await session.respond(to: "Text:\n\(part)", generating: Reading.self).content } }
                    catch is TookTooLong { continue }
                }
                guard let r = answer else { throw TookTooLong() }
                chunks.append(["ok": true,
                               "doc": ["kind": r.kind, "date": orNull(r.date), "issuer": orNull(r.issuer), "author": orNull(r.author), "title": orNull(r.title)],
                               "proposals": r.proposals.map(proposal)])
            } catch {
                chunks.append(["ok": false, "error": error is LocalizedError ? error.localizedDescription : "\(error)"])
            }
        }
        out(["available": true, "reason": NSNull(), "chunks": chunks])
    }
}
