# Vault pipeline

The code that builds a personal health vault: one SQLite file, `health.sqlite`, made from a person's original files. [Bitácora](https://github.com/nthchild2/bitacora) reads that file and never writes to it.

This repository holds code only. The vault, the originals, the text read from documents and the person's record all stay on their computer. `.gitignore` allows a short list of code files and ignores everything else, so a personal file can't be committed by accident.

## Layout

The repository is the `health-data` folder, which sits inside the folder of originals.

| Path | What it is | In the repository |
|---|---|---|
| `loaders/build_db.py` | Builds `health.sqlite` in stages, one per source | Yes |
| `loaders/intake.py` | Takes a person's exports and builds their vault in a folder of their own | Yes |
| `loaders/archive.py` | Packs the originals into zip files and verifies every file by SHA-256 | Yes |
| `pipeline/build2.py` | Writes the record file (`core.json`) and the document list that `build_db.py` loads | Yes |
| `pipeline/originals.py` | Where a person's originals are, from `sources.json`, for the scripts below | Yes |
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
| `sources.json` | The folder of originals, the home time zone, where each source is inside that folder, and what goes into each archive |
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

`intake.py` takes the files a person gives and builds their vault in a folder of their own, with nothing set up by hand. It recognises each file by what is inside it: the zip the Health app makes ("Export All Health Data"), a copy of a ResMed CPAP card (a folder or a zip), and a Google Takeout that holds Google Fit. Anything else is reported and left out. Each file is kept as given in the person's `originals/`; the Apple export is read straight from its zip, and only a zipped CPAP card is also unpacked, since its files are read in place. The home time zone is the one their watch or phone named most often, or `--tz`. The record's `sources.json` is written for them, and any other record files already in their folder are kept. The vault is `<their folder>/health.sqlite`; open it in Bitácora with `VAULT_DB`.

Every script takes the person's folder from `VAULT_HOME`: their record, the files worked out from their originals, previews and vault. Without it, that folder is this repository's own, as for the first vault. Running `intake.py` again with a later Apple export keeps it beside the earlier one, under its own export date, and rebuilds from the latest.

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

`build_db.py` takes stage names to rebuild one source on its own, for example `python3 -I loaders/build_db.py cpap`. Every build ends with the `times` stage, which gives each time of day a universal time and puts trips on the clock of the place where they happened.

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

## The scripts that read the originals

The scripts in `pipeline/ah`, `pipeline/cpap`, `pipeline/spo2` and `pipeline/img` find a person's originals through `pipeline/originals.py`, which reads `sources.json` as the builders do. Each writes its usual file in `pipeline/` (or the path given as its argument), and a person without that source gets an empty file:

```bash
python3 -I pipeline/ah/all.py
```

- `ah/all.py`, `ah/ecg.py`, `ah/routes.py`: daily values, ECGs and workout routes from the Apple Health export, read from its folder or, when that is gone, from `apple_health_zip`.
- `cpap/str.py` and `cpap/full.py`: the CPAP card's daily summary and each night's summary, including the pressure delivered (`d50`, `d95`) beside the pressure at the mask (`p50`, `p95`). The card has to be a folder; unpack it from the archive first if it is only there.
- `spo2/agg.py`: the blood oxygen summary that the record's text quotes (`{spo2 n}`, `{spo2 asleep.med}` and the rest). It reads every reading in the Apple Health export and matches each to the sleep the watch recorded (`ah/all.json`) and to the time on the CPAP mask (`cpap/nights2.json`), so it runs after `ah/all.py` and `cpap/full.py`. `build2.py` stops when the summary and `ah/all.json` come from different exports, as they do after a build by hand that skipped this script.
- `img/us2jpg.py`: previews for the ultrasound and X-ray folders that match `scan_folder_pattern`.
- `cpap/datalog.py` reads the card too, but nothing reads what it writes.

`pipeline/watch` still works from the retired dashboard's files, so it is not run. Nothing reads what it wrote (`watch/bystage.json`, which `build2.py` copies into `core.json`): Bitácora works out breathing events by sleep stage from the vault itself.
