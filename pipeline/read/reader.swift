// Read parts of a medical document with Apple's on-device model (FoundationModels) and print what they say, as "a reading":
// {"available", "reason", "chunks": [{"ok": true, "doc": {...}, "proposals": [...]} or {"ok": false, "error": "..."}]}.
// With "answer" in the input, the parts are a person's own words in answer to a question about their health, and each part comes back
// as {"ok": true, "proposals": [...]}: no "doc", and the proposals are of the kinds a person tells (see Said).
// Each part gets its own session; an error on one part (a guardrail refusal, a part too long for the context) is reported for that
// part and the next one is read. readers.py builds and runs this; nothing here writes a file.
// Build:  swiftc -O -parse-as-library reader.swift -o .build/reader
// Run:    .build/reader --check                      prints {"available": bool, "reason": str|null}
//         echo '{"chunks": ["..."]}' | .build/reader  prints a reading
//         echo '{"chunks": ["..."], "answer": {"section": "Conditions", "question": "...", "kinds": ["condition"]}}' | .build/reader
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
@Generable struct Said {
    @Guide(description: "what this is: fact, condition, medication, procedure, symptom, effect, careTeam, goal, question, testWanted, idea, unknown or event",
           .anyOf(["fact", "condition", "medication", "procedure", "symptom", "effect", "careTeam", "goal", "question", "testWanted", "idea", "unknown", "event"])) var kind: String
    var key: String?; var value: String?
    var name: String?; var status: String?; var since: String?; var basis: String?; var treatedWith: String?
    var dose: String?; var howOften: String?; var start: String?; var stop: String?; var still: String?; var whyStopped: String?
    var by: String?; var changed: String?
    var date: String?; var place: String?; var why: String?
    var area: String?; var item: String?; var howLong: String?; var betterWorse: String?
    var treatment: String?; var effect: String?; var note: String?
    var role: String?; var text: String?; var title: String?; var category: String?
    @Guide(description: "a short run of the text's own words this comes from, copied exactly as written") var quote: String
}

@Generable struct Answer { var proposals: [Said] }

let answerInstructions = """
You read what a person wrote about their own health in answer to a question, in Spanish or English, and list what it states, \
for that person's record. Take only what the text states: never add, guess or complete anything.
Give a date only as the person gave it: YYYY for a year, YYYY-MM for a month and a year, YYYY-MM-DD for a full date. \
Never invent a day or a month, and leave a date out when the text gives none.
Make one proposal for each thing said:
a medicine they take or took (medication): name, dose, howOften, start, stop, still (yes or no), whyStopped, by (who prescribed it);
a disease or diagnosis (condition): name, status (active, being looked into or past), since, basis (diagnosed or suspected), \
treatedWith;
a surgery or procedure (procedure): name, date, place, by, why;
a symptom (symptom): area (the part of their life or body, such as sleep, mood, digestion) and item (one thing they notice), \
howLong, betterWorse (what makes it better or worse); one proposal for each item;
what a medicine did (effect): treatment (the medicine), area, effect (better, worse, mixed, none or unclear), note;
a person who treats them (careTeam): name, role, place;
a fact about them (fact): key and value, where key is exactly one of name, birth_date, sex, height_cm, blood_type, drug_allergies, \
other_allergies, tobacco, alcohol, location, family_history;
what they want (goal), a question for their doctors (question), a test they would like (testWanted), an idea of their own (idea), \
something nobody knows yet (unknown): the words in text;
anything else that happened, such as a fall, a hospital stay or a move (event): title, date, category (illness, injury, visit, \
procedure or other).
A medication's changed is the date of a change the person says happened ("lo subieron a 20 en marzo de 2025" has dose 20 and \
changed 2025-03); leave it out otherwise.
Every proposal has a quote: a short run of the text's own words that shows it, copied exactly as written, with its accents, \
abbreviations, typos and spacing; never corrected, never put in quotation marks, and never words joined from different places.
Keep the names and words in the person's language. Leave out any field the text doesn't give.
"""

func said(_ p: Said) -> [String: Any] {
    var d: [String: Any] = ["kind": p.kind, "quote": bare(p.quote)]
    let fields: [(String, String?)] = [("key", p.key), ("value", p.value), ("name", p.name), ("status", p.status), ("since", p.since),
        ("basis", p.basis), ("treatedWith", p.treatedWith), ("dose", p.dose), ("howOften", p.howOften), ("start", p.start), ("stop", p.stop),
        ("still", p.still), ("whyStopped", p.whyStopped), ("by", p.by), ("changed", p.changed), ("date", p.date), ("place", p.place),
        ("why", p.why), ("area", p.area), ("item", p.item), ("howLong", p.howLong), ("betterWorse", p.betterWorse),
        ("treatment", p.treatment), ("effect", p.effect), ("note", p.note), ("role", p.role), ("text", p.text), ("title", p.title),
        ("category", p.category)]
    for (k, v) in fields {
        guard let v = v?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty, v.lowercased() != "null" else { continue }
        d[k] = v
    }
    return d
}

/// A kind as the reader names it: care_team is careTeam.
func camel(_ s: String) -> String {
    let parts = s.split(separator: "_")
    return parts.enumerated().map { $0.offset == 0 ? String($0.element) : $0.element.prefix(1).uppercased() + $0.element.dropFirst() }.joined()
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
        // a person's answer: its section, the question asked and the kinds it mostly holds go before each part
        var asked: String? = nil
        if let a = obj["answer"] as? [String: Any] {
            let kinds = (a["kinds"] as? [String] ?? []).map(camel).joined(separator: ", ")
            asked = "Section: \(a["section"] as? String ?? "")\nQuestion: \(a["question"] as? String ?? "")\nExpect mostly: \(kinds)\nAnswer:\n"
        }
        for part in parts {
            do {
                if let asked {
                    var answer: Answer? = nil
                    for _ in 1...2 where answer == nil {
                        let session = LanguageModelSession(model: model, instructions: answerInstructions)
                        do { answer = try await withDeadline(perTry) { try await session.respond(to: asked + part, generating: Answer.self).content } }
                        catch is TookTooLong { continue }
                    }
                    guard let r = answer else { throw TookTooLong() }
                    chunks.append(["ok": true, "proposals": r.proposals.map(said)])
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
