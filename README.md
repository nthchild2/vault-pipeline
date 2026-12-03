# Vault pipeline

The code that builds a personal health vault: one SQLite file, `health.sqlite`, made from a person's original files. [Bitácora](https://github.com/nthchild2/bitacora) reads that file and never writes to it.

This repository holds code only. The vault, the originals, the text read from documents and the person's record all stay on their computer. `.gitignore` allows a short list of code files and ignores everything else, so a personal file can't be committed by accident.

## Layout

The repository is the `health-data` folder, which sits inside the folder of originals.

| Path | What it is | In the repository |
|---|---|---|
| `loaders/build_db.py` | Loads what a person gives into `health.sqlite`, adding to what it holds, and loads their record | Yes |
| `loaders/intake.py` | Takes a person's exports and builds their vault in a folder of their own, or adds to the vault that is there | Yes |
| `loaders/archive.py` | Keeps the originals: in one zip that holds each file once, or in a zip per collection, every file verified by SHA-256 | Yes |
| `pipeline/build2.py` | Writes the record file (`core.json`) and the document list that `build_db.py` loads | Yes |
| `pipeline/originals.py` | The person's folder and their record's `sources.json`, for the scripts below | Yes |
| `pipeline/vault.py` | The person's vault, read-only, for the summary scripts | Yes |
| `pipeline/ah`, `cpap`, `spo2`, `watch` | Read the Apple Health export and the CPAP card into the files `build2.py` uses | Scripts only |
| `pipeline/labs`, `extract` | Read lab values and facts out of document text | Scripts only |
| `catalogue` | The lab catalogue: standard panels and tests, and the names reports print for them. Holds no one's data | Reference data |
| `testvault` | A made-up person who stands in for a second vault, written by `make.py` from a fixed seed, and the tests that build her | Yes |
| `pipeline/img` | Read scan headers and make slice previews | Scripts only |
| `pipeline/*.swift`, `pipeline/tools` | Text recognition and PDF tools for macOS (Vision, PDFKit) | Source only, not the built tools |
| `record/` | The person: profile, treatments, timeline edits, where their originals are, and how each batch of documents was read | No |
| `health.sqlite`, `previews/`, `pipeline/**/*.json`, `pipeline/txt*`, `pipeline/ocr` | The vault and everything worked out from the originals | No |

## The record

Nothing about the person is written in the code. The scripts read it from `record/`, or from the folder named in `VAULT_RECORD`:

| File | Holds |
|---|---|
| `sources.json` | The home time zone, the folder of originals (scans and documents are read from it), and `originals_zip`: the one zip that keeps every original, if the person has one. It does not say where an export is: the vault holds what was read |
| `person.json` | The profile, each fact with where it comes from |
| `labs.json` | The lab reports on file with their sample dates, values read by hand, corrections, and the calculated labs with their limits |
| `base.json` | The record as it first stood: follow-ups, timeline, conditions, studies and curated lab values. Optional: a new record has none |
| `record.json` | Edits applied on top of `base.json`, in order, and the list that compares the person's own history with the documents. With no base, its `add` edits build each section from nothing |
| `treatments.json` | Courses, single doses, effects and open questions |
| `documents.json` | File names that stay out of the record, and the names that mark invoices, insurance forms and clinical notes |
| `imaging.json` | Each scan's folder, title, date, report and summary, and how its previews are made |
| `readings/` | One script per batch of new material, saying which document says what. Each checks every fact against the document's recognised text |

Text in the record can carry numbers worked out at build time, written as `{what arguments|format}`: for example `{month rhr 2026-01|.0f}` is that month's mean resting heart rate as a whole number. A template that names something unknown stops the build.

## Nothing is required

Every file of the record is optional, and so is every source. With no record and no data, both builders still run and write an empty record file and an empty vault. A person with no CPAP, no scans or no lab reports gets those parts empty. `sources.json` needs only `originals` and `home_time_zone`; a source it doesn't name is skipped.

If text in the record quotes a number from a source that has no data, the build stops and names the text, so a blank can't slip through.

## A new person

```bash
python3 -I loaders/intake.py /path/to/their/folder export.zip
```

`intake.py` takes the files a person gives and builds their vault in a folder of their own, with nothing set up by hand. It recognises each file by what is inside it: the zip the Health app makes ("Export All Health Data"), a copy of a ResMed CPAP card (a folder or a zip), copies of the card's daily summary kept from earlier, and a Google Takeout that holds Google Fit. Anything else is reported and left out. The home time zone is the one their watch or phone named most often, or `--tz`. The vault is `<their folder>/health.sqlite`; open it in Bitácora with `VAULT_DB`.

Every script takes the person's folder from `VAULT_HOME`: their record, the files worked out in `pipeline/`, previews and vault. Without it, that folder is this repository's own.

## Adding to a vault

```bash
python3 -I loaders/intake.py /path/to/their/folder "/Volumes/NO NAME"
```

The same command, given a folder that already holds a vault, adds what is new. Nothing that was read earlier needs to be on disk: the vault is the base, and an original is read once, when it is given.

- **A CPAP card copy** adds the session files the vault lacks, told by name and size (a file that has grown since the last copy is read again in its place), merges the daily summary day by day, and keeps the earlier version of a settings file that changed.
- **An Apple Health export** is loaded whole, since every export holds the whole history. Records the vault held and the export does not (Apple replaces dense samples with averages after some months) move to `records_earlier` with their metadata and beats; workouts, ECGs, routes and activity summaries the export no longer holds stay where they are.
- **A Google Takeout** adds what the vault lacks and takes nothing away.

The run works on a copy of the vault (`health.sqlite.loading`) and replaces the vault only when every step has run. A step that stops leaves the vault and the files in `pipeline/` exactly as they were, and the answer names what could not be read. The table `loads` says what was loaded and when, and `loaded_files` the size of each card file. A vault built before loads were recorded gets both from what it holds, on its first run.

What was given is then kept. With `originals_zip` set in `sources.json`, it goes into that one zip (`loaders/archive.py add`): each file once, a file that changed between copies under a dated path, every new member read back against its SHA-256, and the zip's manifest copied to `record/originals-manifest.json`. A given file that lies inside the person's folder then goes to the Trash; one given from elsewhere, such as a mounted card, is left alone. Appending to a zip kept in a cloud folder downloads it and uploads it again whole. Without `originals_zip`, the given files are copied into the person's `originals/`.

To build a vault from nothing, put each load back in order with `python3 -I loaders/archive.py restore <load id> <folder>` and give the folders to `intake.py`.

## A new lab report

```bash
python3 -I loaders/add_lab_report.py report.pdf
```

```bash
python3 -I loaders/add_lab_report.py report.pdf --add
```

The first command changes nothing. It reads the PDF's text and shows each value that would be read, with the line it came from (marked `read?` when words stand between the test's name and the value: worth a look), each line it skipped and why, and every line that looks like a result but matches no test. A value another report of the same sample date already gave is shown as skipped: the first value of a test on a date wins. Results in words, such as a urinalysis or serology, are not read from an added report yet. The date is the day the sample was taken, read from the report's "Fecha Toma"; give `--date YYYY-MM-DD` when it isn't printed that way. A scanned PDF, with no text in it, isn't read yet.

When a value is missing, the catalogue doesn't know the lab's wording for it: add that wording to the test's `printed` list in `catalogue/labs.json` (or add the test), and run the first command again. That file is the only list of lab names. The extractor, `pipeline/labs/extract.py`, finds values by the wordings in it, trying the longest first among the wordings of every test, read or not, so "Colesterol HDL" is never read as "Colesterol" and "Glucosa en orina" never as blood glucose; a wording of four letters or fewer (IgG, TSH) must be followed by its value, and a "+" a lab prints before an accredited test is allowed. Lines that look like a result but match no wording are kept in `pipeline/labs/unmatched.json`; the review also lists the lines skipped. A line that looks like neither, such as a value in words, is not listed.

`--add` keeps the PDF as given in the folder of originals (a Salud Digna report is named by its folio, `RSV…`; any other by its own name), saves its text, lists it with the other documents, adds it to the lab reports in `record/labs.json` with its sample date, and rebuilds the lab values, the record, the source list and the search index. A file of the same name already among the originals is never replaced, and a report already added is refused, whatever its name: the review compares it with each lab report on file, by the bytes of its kept original and by its text. If any step fails, the add is undone (the record, the document list, the text and the kept PDF go back to how they were) and the steps that ran are run again, so the vault matches the record; the error carries the failing step's own message. The archive isn't updated; `loaders/archive.py` takes the new file in on its next run.

## Build

You need Python 3 (the vault is built with 3.14), and macOS for the Swift tools.

```bash
python3 -I pipeline/build2.py
```

```bash
python3 -I loaders/build_db.py
```

A build has two parts, with the summary scripts between them, and `intake.py` runs them in order: `build_db.py load` puts what was given into the vault, the scripts in `pipeline/` work their summaries out from the vault, `build2.py` writes the record file, and `build_db.py record` loads the record. `build_db.py` followed by stage names runs just those, for example `python3 -I loaders/build_db.py record sources fts` after an edit to the record. The stages that read an export (`apple`, `cpap`, `fit`) do nothing unless `intake.py` gave them one. Every build ends with the `times` stage, which gives each time of day a universal time and puts trips on the clock of the place where they happened.

`build_db.py` writes only to the vault of the folder `VAULT_HOME` names. It does not read `VAULT_DB`, which is Bitácora's name for the vault it shows.

```bash
python3 -I loaders/archive.py verify
```

## Tests

```bash
python3 -I testvault/test_build.py
```

`testvault/make.py` writes a made-up person, Elena Prueba Sanz: six months of Apple Health from a watch and a phone, a trip abroad, three lab reports, a clinical note, an ultrasound report, treatments, conditions and follow-ups. It copies this repository's code into a new folder with her originals and record, and builds her vault there, so the vault next to the code is never touched. `--empty` builds a person with nothing. The tests build both and check what is in them, including that every lab result is catalogued and quoted, that her trip is on the clock where she was, and that a second build changes nothing. Bitácora's own tests use the same script to open every screen on both.

```bash
python3 -I testvault/make.py /tmp/elena
```

## Rules the code keeps

- Originals are only read. Nothing is changed or deleted.
- Every value keeps its source file, and a fact from a document keeps the exact words it rests on. A fact is marked verified only if those words are in the document's text.
- ID documents, bank and payment details, and amounts are left out.
- Where two sources disagree, both are kept.

## The summaries

The scripts in `pipeline/ah`, `pipeline/cpap` and `pipeline/spo2` work out, from the vault (`pipeline/vault.py`), the summaries the record's text quotes. Each writes its usual file in `pipeline/` (or the path given as its argument), and a person without that source gets an empty file. They read no original: the scripts as they were when they did are kept in `testvault/reference/`, and the tests compare the two.

```bash
python3 -I pipeline/ah/all.py
```

- `ah/all.py`, `ah/ecg.py`, `ah/routes.py`: daily values, ECGs and workout routes from the Apple Health tables. Days, nights and hours are on the home clock, taken from each record's universal time, since the vault's own clock columns follow the person on trips.
- `cpap/str.py` and `cpap/full.py`: the CPAP's daily summary (the days of the most recent copy of the card, in order) and each night's summary, including the pressure delivered (`d50`, `d95`) beside the pressure at the mask (`p50`, `p95`).
- `spo2/agg.py`: the blood oxygen summary (`{spo2 n}`, `{spo2 asleep.med}` and the rest). It matches every reading to the sleep the watch recorded (`ah/all.json`) and to the time on the CPAP mask (`cpap/nights2.json`), so it runs after `ah/all.py` and `cpap/full.py`.
- `img/us2jpg.py` still reads original files: it makes previews from the ultrasound and X-ray folders that match `scan_folder_pattern`.

`pipeline/watch` still works from the retired dashboard's files, so it is not run. Nothing reads what it wrote (`watch/bystage.json`, which `build2.py` copies into `core.json`): Bitácora works out breathing events by sleep stage from the vault itself.
