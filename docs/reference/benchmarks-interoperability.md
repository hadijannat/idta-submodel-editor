# Benchmarks and interoperability checks

Use these tools to measure a change to Supplier Studio or to check what survives a package exchange. All inputs are fictional. The measurements and local read-back run offline. Only the optional receiver command writes to another system.

| Tool | What it does | Tier |
| --- | --- | --- |
| `frontend/tests/studio-benchmark.test.ts` | Times editing, catalogue indexing, search and product-list checks in the browser code | `unit` |
| `backend/scripts/studio_benchmark.py` | Times review, batch review, buyer rules, hand-over, opening and incoming inspection through the service | `local-api` |
| `backend/scripts/studio_interop.py local` | Compares a reviewed package with what Studio's own reader and BaSyx Python read back | `local-api`, `sdk-read-back` |
| `backend/scripts/studio_interop.py receiver` | Sends the package to a receiver you name and compares what it returns | `stock-receiver`, `patched-receiver`, `live-external` |

The ordinary test suites exercise the workloads at small sizes and check the results. They have no performance thresholds. The standard measurement runs and probes against real receivers are opt-in.

## Seven kinds of evidence

Each result names the route that produced it. The input is a separate part of the evidence.

| Kind | What produced it | What it cannot tell you |
| --- | --- | --- |
| `unit` | Functions called directly without the service or a browser | Whether the service or a browser behaves the same |
| `synthetic` | Fictional products built from the pinned quick starts and a seed | How your own data behaves |
| `local-api` | The service's HTTP interface, called inside the test process | Anything about a deployed server, its proxy or its network |
| `sdk-read-back` | The package read by BaSyx Python, a separate implementation | How any server stores or returns it |
| `stock-receiver` | An unchanged receiver that you started on this machine | Other versions, other configurations |
| `patched-receiver` | A receiver that you changed. The report carries your description of the change | The behavior of the unchanged product |
| `live-external` | A system on another machine | Anything after the moment of the probe |

`synthetic` describes the input of every tool on this page. The six other rows are the possible result tiers. See [receiver prerequisites](#a-receiver-you-name) before sending a package.

## Benchmarks

### Run

Install the [backend and frontend development dependencies](https://github.com/hadijannat/idta-submodel-editor#develop-and-verify) first. Activate the Python environment and run the commands from the repository root.

```bash
# Service: review, batch, rules, hand-over, opening, inspection
PYTHONPATH=backend python backend/scripts/studio_benchmark.py run --out candidate.json

# Browser code: editing, indexing, search, product lists
(cd frontend && STUDIO_BENCH_OUT=../frontend.json npm run bench:studio)
```

`run` accepts `--profile check|standard`, `--seed`, `--warmups`, `--repetitions`, `--only <workload>` (repeatable) and `--no-memory`. The frontend run reads `STUDIO_BENCH` (the profile), `STUDIO_BENCH_SEED` and `STUDIO_BENCH_OUT`. Use an unsigned decimal seed from 0 through 4294967295. Both tools default to 20261218. Without `STUDIO_BENCH_OUT` Vitest prints the report alongside its test output. `npm run bench:studio` sets `STUDIO_BENCH=standard` in the way a POSIX shell does. In Windows `cmd`, set the variable yourself and run `npx vitest run tests/studio-benchmark.test.ts`.

| Profile | Warm-ups | Repetitions | Service sizes | Browser-code sizes |
| --- | --- | --- | --- | --- |
| `check` | 0 | 1 | 3 products per batch, 4 field rules | 12 products |
| `standard` | 2 (service), 3 (browser code) | 15 (service), 25 (browser code) | 10 and 50 products per batch, 8 and 24 field rules | 100 and 1,000 products |

### What each workload checks

Preparation and negative controls run before timing. Each repetition runs the operation, stops the timer and checks the result. A failed check ends that workload. Previously verified samples remain available without summary statistics. Other workloads can still run. Any failure, empty selection or unknown workload causes exit code 1.

The service uses a single in-process HTTP client and event loop. Times include request encoding, the route and the client call, including response status handling and JSON decoding for POST requests. The read checks decode GET responses after timing. The health request gives a reference for this overhead. Startup and shutdown of unrelated application tools are excluded.

| Workload | Work | Check on every repetition |
| --- | --- | --- |
| `edit-create-product` | Create a product with five submodels from the quick starts and fill the serial number | Five submodels, fresh identifiers, intact shell links and definitions, the field holds the text |
| `edit-duplicate-product` | Duplicate that product | New identifiers, unchanged definitions and source, manufacturer retained, serial cleared |
| `edit-compare-versions` | Compare two versions that differ in one field | Exactly that one change is reported |
| `index-catalogue` | Index the full pinned catalogue (75 published and 9 deprecated lines, 235 releases) | No release is lost, guided releases are marked |
| `search-catalogue`, `search-guides` | Six nonempty queries and one empty query per index, plus a guided-only catalogue filter (8 catalogue and 7 guide calls) | Known numbers and names are found, a nonsense word finds nothing, and all expected releases and guides are present |
| `validate-product-list-N` | Check N products for missing input and shared identifiers | Every fifth product lacks its manufacturer name, two share an identifier, and exactly those are reported |
| `index-product-list-N`, `search-product-list-N` | Build the list rows and filter them | Every product is in the expected state, the serial number identifies one product and the filters return the expected products |
| `health` | Read `GET /health` | The service reports a healthy state |
| `quick-starts`, `catalogue`, `requirement-fields` | Read the pinned quick starts, the catalogue and the buyer fields of 02006 | Non-empty, same bytes on every repetition |
| `review-product` | Review a JSON AASX without an attachment. The buyer allows an independent reader warning | Ready, digest matches the package bytes and Studio reopens the package |
| `review-product-reader`, `review-product-xml` | Review a second product with one attachment in JSON and XML AASX. The buyer requires the independent reader to pass | Ready, digest matches the package bytes and the reader confirms the model, identifiers and attachment |
| `requirements-validate-N` | Validate a buyer request with N field rules | The complete request matches, including the schema version and all N rules |
| `requirements-evaluate-N` | Review a product against N field rules | All N pass. A second product that breaks a rule is refused before timing starts |
| `review-batch-N` | Review N products as one batch | N products ready, the ZIP holds N packages and a manifest, digests match |
| `deliver` | Issue the hand-over for a reviewed product | The ZIP has exactly the four expected members, the reviewed bytes, a matching product digest and the buyer's request |
| `open-aasx`, `open-delivery` | Open a package and a hand-over again | The model and the embedded file equal what was reviewed. The hand-over also retains the buyer's terms, including JSON types |
| `inspect` | Incoming inspection against the buyer's own copy of the request | Passed and matched. The same hand-over against other terms is refused before timing starts |

Studio invokes BaSyx on all three single-product AASX reviews after its own round trip succeeds. In the workload sizes, `reader_required` records whether a reader failure blocks delivery and `files` counts embedded files. When the reader is optional, the checked result includes its `reader_status`. A warning is allowed. A change from `passed` to `different` or `unreadable` makes the comparison inconclusive even if the package bytes are identical. The two JSON workloads differ in product, attachment count and buyer policy. Subtracting their timings cannot isolate the cost of the independent reader.

Service products start from the checked-in 02006 quick start. Each generated shell, asset and submodel ID starts with `urn:example:benchmark:`. The original semantic IDs and concept descriptions are retained. The generated logo is an SVG. The same seed gives the same product and buyer terms. A hand-over receipt can have a different timestamp or compressed size. The delivery check verifies the ZIP digest on every call and compares the embedded package and request across repetitions.

Browser-code workloads use all five pinned quick starts, including the 35 concept descriptions of Digital Nameplate v4.0. The browser test reads a JSON snapshot of the installed [IDTA package and attribution](https://github.com/hadijannat/idta-submodel-editor/blob/main/backend/app/services/studio/resources/NOTICE.md). A backend test compares that snapshot with the decoded package. Node verifies the package digest and the four JSON sources. The editor generates fresh identifiers, so checks compare their uniqueness and links as well as definitions, field values and counts.

To reproduce the test snapshot from the installed pin, run the following from the repository root. This overwrites only the compressed test snapshot. Compare the decoded JSON when gzip versions differ.

```bash
PYTHONPATH=backend python - <<'PY'
import gzip, json
from pathlib import Path
from app.services.studio.model_sources import quick_start
data = json.dumps(quick_start("02006"), separators=(",", ":"), ensure_ascii=False).encode()
Path("frontend/tests/benchmarks/02006-4.0.json.gz").write_bytes(gzip.compress(data, mtime=0))
PY
```

### What a report records

- `environment` records the Git revision, tracked changes (including staged files), Python or Node and V8, OS release, processor, logical processors, physical memory in bytes and service package versions. Untracked files, including new reports, do not set `uncommitted_changes`. Run from a clean checkout and record any copied benchmark files separately. Git fields are null without a checkout. The service reads processor model and memory from Linux procfs or macOS sysctl, leaving unavailable fields null. Host names, user names and folders are omitted.
- `profile`, `seed`, `warmups`, `repetitions` and the sizes of every workload.
- `samples_ms`: every timed repetition in the order it ran. `median_ms`, `p95_ms`, `min_ms`, `max_ms`, `mean_ms`, `stdev_ms` are computed from them. With fewer than 20 samples the 95th percentile is the slowest sample.
- `memory_tracing` records whether the service ran an extra traced pass. Use the same mode for every round on both sides. Timed runs refuse an active `tracemalloc` profiler even with `--no-memory`. For earlier reports the comparator infers the mode from peak measurements on successful workloads. It rejects mixed modes and incomplete peak data.
- `python_peak_bytes` measures the peak Python allocation traced during one extra, untimed operation, before its result check. Native allocations can be absent. The browser-code run omits memory because Node garbage collection makes short heap readings unreliable.
- `max_rss` records the high-water mark of the whole service process in bytes on Linux and macOS, including startup, and is null elsewhere. Pooled service reports retain the largest available peak for each workload and the largest process high-water mark.
- `errors` and `failure_count` describe failures. Each workload records `checked`, the facts of each successful timed repetition in `results` and, when there are samples, their agreement in `stable`. Read workloads also reject byte changes during warm-up or the memory pass.

### Check the frontend report with Python

To catch a format mismatch before a longer run, write a small browser-code report and pass it to the service comparator. This checks compatibility and the result of every workload. Both sides use the same file, so these numbers say nothing about performance.

```bash
reports=$(mktemp -d)
(cd frontend && STUDIO_BENCH=check STUDIO_BENCH_OUT="$reports/browser.json" npx --offline vitest run tests/studio-benchmark.test.ts)
PYTHONPATH=backend python backend/scripts/studio_benchmark.py compare \
    --baseline "$reports/browser.json" --candidate "$reports/browser.json" --out "$reports/check.json"
```

Run the browser-code comparison in full repository checkouts. It reads the pinned resources in the sibling backend directory. Keep Vitest coverage and profiling off on both sides. The saved Node reports cannot distinguish these settings.

### Compare two checkouts

```bash
git worktree add --detach ../baseline origin/main
PYTHONPATH=backend python backend/scripts/studio_benchmark.py matched \
    --baseline ../baseline --candidate . --rounds 3 --out matched.json
```

Run these commands from the candidate repository root using the same installed Python dependencies for both checkouts. Both the service and browser benchmarks execute code from the selected checkouts with your permissions and environment. Use only trusted checkouts in a development environment without unrelated credentials. `matched` starts a fresh process for each whole run. The baseline goes first in odd rounds and the candidate goes first in even rounds. Three rounds run in order AB, BA, AB. This reduces order bias but a short burst of load can still affect one side. Each workload must complete all rounds with the same sizes and settings. The report pools samples per side.

For browser code, use the same test files on both sides. The commands below assume a fresh baseline without these files, the same pinned templates, compatible editor interfaces and installed dependencies in both frontends. They also work when the baseline has no `bench:studio` script. Run from the candidate root. Keep the two checkouts separate and use a scratch baseline so you do not overwrite existing work.

```bash
mkdir -p ../baseline/frontend/tests/benchmarks
cp frontend/tests/studio-benchmark.test.ts ../baseline/frontend/tests/
cp frontend/tests/benchmarks/studioBenchmark.ts frontend/tests/benchmarks/02006-4.0.json.gz ../baseline/frontend/tests/benchmarks/
reports=$(mktemp -d)
measure_studio() {
    (cd "$1/frontend" && STUDIO_BENCH=standard STUDIO_BENCH_OUT="$reports/$2.json" npx --offline vitest run tests/studio-benchmark.test.ts)
}
measure_studio ../baseline base-1
measure_studio . cand-1
measure_studio . cand-2
measure_studio ../baseline base-2
PYTHONPATH=backend python backend/scripts/studio_benchmark.py compare \
    --baseline "$reports/base-1.json" "$reports/base-2.json" \
    --candidate "$reports/cand-1.json" "$reports/cand-2.json" --out "$reports/compare.json"
```

The table gives medians, candidate divided by baseline, noise, a verdict and agreement of the checked results. JSON also includes p95 and sample counts. The command exits with 1 for an empty comparison, errors, incomplete workloads, unstable or different results, or differences in sizes, settings or environment. Tier, profile, seed, warm-ups, repetitions, rounds, memory tracing and all recorded runtime and hardware fields must match. Commit and tracked changes must agree within each pool and can differ between sides. Use only your own reports. The command rejects two saved rounds in one pool if the workload names and ordered sample times all match. File names, formatting, timestamps and summary statistics do not distinguish copies. Two genuine rounds with identical times can also trigger this guard, especially with a single sample. Keep the original reports and collect a fresh round in that case. You can compare a report with itself by listing it once on each side. The guard cannot prove that a report is authentic or that two runs were independent. Saved diagnostics are counted with generic messages. The `compare` command matches the original runtime and hardware fields before reducing each side’s environment to the Git revision and tracked edit flag for output. Keep the originals for detail.

For timing, compare the larger median divided by the smaller against one plus the noise fraction defined below. A ratio above this threshold means `slower` for a larger candidate median and `faster` for a smaller one. All other cases are `within noise`. The verdict alone never fails a check. Only interpret timing when the comparison exits successfully. For example, a row can say `within noise` and still say `no` under **Same result**. That combination fails the comparison. Investigate the changed output before drawing a conclusion about speed.

### Noise and limits

For each side take the median absolute deviation from its median and divide by that median. The noise fraction is the largest of 0.10 and three times either side’s relative deviation. A single extreme duration has much less influence on this estimate than on a range. This symmetric rule is a heuristic. It gives no confidence interval.

- The numbers describe one machine at one moment. Do not compare a report from one machine with a report from another.
- Shared runners and laptops on battery vary by tens of percent between runs. For that reason no test and no CI job fails on a timing. Close other work, use `matched`, and repeat a surprising result before acting on it.
- The service runs inside the measuring process. There is no network, proxy, TLS, process start or concurrent user in these numbers.
- The browser-code workloads run in Node. They do not include rendering, IndexedDB or a real browser's engine.
- The sizes stop at 50 products per batch and 1,000 products in a list. Larger catalogues are not measured.

## Interoperability

### Local comparison

```bash
PYTHONPATH=backend python backend/scripts/studio_interop.py local --out interop.json
PYTHONPATH=backend python backend/scripts/studio_interop.py local --format aasx-xml
```

By default, `local` reviews one fictional Digital Nameplate v4.0 product with an embedded file in both AASX encodings. Select `--format aasx-json` or `--format aasx-xml` to check only one. For each encoding the command verifies the package digest and hands the **same bytes** to Studio's opening route and to BaSyx Python. Each reader is compared with the reviewed input.

| Compared | How |
| --- | --- |
| Model | Match shells, submodels and concept descriptions by ID. Reject duplicate or missing IDs. Compare the records field by field, including types and ordered lists |
| Identifiers | Record IDs and the global and specific asset identifiers of shells and nested entities |
| References | Each reference, including its type and ordered keys, by position |
| Semantics | Semantic IDs, supplemental semantic IDs and `valueId` by position, plus `isCaseOf` and embedded data specifications of concept descriptions |
| Attachments | SHA-256 of embedded files and inline blobs at the product's element paths. Compare media types where both readers report them |

The comparison uses the decoded values directly. A nested reference contributes one position per occurrence without making a full text copy of its descendants at each level. The JSON preserves exact and equivalent results separately. The terminal table gives a verdict for each part.

| Result | Meaning |
| --- | --- |
| `matches` | All compared fields match in the views available from the reader |
| `equivalent` | They match after Studio's independent read-back comparison accounts for set order or explicit defaults |
| `different` | Some other change or loss remains |

This is a model comparison. ZIP encoding, timestamps, packaging metadata and unreferenced archive parts fall outside its scope. BaSyx Python exposes `ConceptDescription.isCaseOf` as a set. On that route only, the tool sorts its members on both sides before either comparison, preserving duplicates and key order within references. It cannot certify the original order of that set. The equivalent view also accounts for other set-valued associations and defaults such as an omitted `Submodel.kind` of `Instance`. A changed reference key, reordered ordinary element list or changed attachment still fails.

An unsuccessful comparison exits with 1. `--exact` also fails when the retrieved model is equivalent but differs in its exact view. A refused command exits with 2. Use `--out` for JSON or read it from standard output. The table goes to standard error.

If report output fails, discard any partial report. An output error can occur after an upload. Check the disposable receiver before trying again, even if no report file exists.

### Recover a reviewed AASX from local BaSyx Java

This command rebuilds a reviewed package from a local BaSyx Java server. It applies only to a Studio-generated AASX that meets all of these conditions.

- It was previously exported and approved.
- It was checked against the original trusted buyer requirement.
- It passes the independent reader.

For receivers that change list order defaults, use the Studio profile described in [Export for BaSyx Java](../features/supplier-studio.md#export-for-basyx-java).

```sh
PYTHONPATH=backend python -m scripts.studio_readback \
  --url http://127.0.0.1:8081 \
  --order original.json \
  --reference reviewed.aasx \
  --out recovered.aasx
```

`--out` must point into an existing folder where no file with that name exists yet. The tool sends only GET requests to the local loopback address. It never uploads data and never contacts external addresses.

For a local receiver that omits embedded binary values from its default
response, add `--with-blob-values`. The tool then requests
`?extent=withBlobValue` on individual submodel reads, using the
[AAS extent modifier](https://industrialdigitaltwin.io/aas-specifications/IDTA-01002/v3.1/specification/interfaces-operation-parameters.html).
It never retries a refused request with a reduced response. A changed or
missing value still prevents the verifier from writing a recovered file.

#### How recovery works

- The tool reads each record by original ID and each attachment by submodel ID and element path. It never follows returned file locations.
- The tool reverses server relocation of `File.value` paths in limited cases only.
- For a relocated file, the server must return the original content and media type. Recovery uses the retrieved bytes and the original package name. The report still shows raw server mismatches in `rawExact` and `rawExactRecords`.
- The rebuilt package must match the local reference byte for byte and pass inspection again. If it does not, the tool produces no recovered package.

Exit codes · `0` success · `1` mismatch · `2` invalid input, I/O error or refused retrieval. Treat any nonzero exit status as a failed recovery. The emitted `status` and `reason` fields explain the failure.

Per AASd-002 in [IDTA 01001 v3.1.2](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/common.html), an `idShort` may contain inner hyphens such as `motor-speed` but must start with a letter and must not end with a hyphen.

Readback treats an omitted qualifier `kind` as the AAS default `ConceptQualifier`, per [IDTA 01001 v3.1.2](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/common.html). If the server adds this default, recovery removes the added key only when the qualifier sits at the same position and otherwise matches exactly. Explicit `kind` values are always preserved. Each recovered omission is counted in `restoredQualifierDefaults`, and the raw payload stays untouched for audit. This rule applies to readback comparison only and never rewrites stored models.

#### XML read-back recovery

XML recovery runs only in `scripts.studio_readback` and only in local mode. The script aligns direct named children of a submodel, collection or entity statement group when both sides hold the same valid, unique `idShort` set with matching types. List items stay positional even when `orderRelevant` is false. Reference keys and operation variables retain their positions. The report counts records that matched without alignment in `rawExactRecords` and realigned groups in `alignedNamedArrays`. See [IDTA 01001 v3.1.2 collection attributes](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/submodel-elements.html) for the official source.

#### Repeat the local BaSyx check

This optional suite checks Studio packages against a local Eclipse BaSyx server. It needs a local Docker engine and refuses `DOCKER_HOST` or any non-local context. It never pulls images, so cache the pinned image first.

```sh
docker pull eclipsebasyx/aas-environment@sha256:8b4dcb8a5d1652185fb230a052a5cacd4eea58e4c79ab145e21352afe89f00b3
```

From the repository root with dependencies installed, run the rapid set of 8 cases.

```sh
STUDIO_TEST_LOCAL_BASYX=1 PYTHONPATH=backend python -m pytest backend/tests/qualify_basyx.py
```

For the full run, add the guide matrix.

```sh
STUDIO_TEST_LOCAL_BASYX=1 STUDIO_TEST_ALL_GUIDES=1 PYTHONPATH=backend python -m pytest backend/tests/qualify_basyx.py
```

All inputs are synthetic. Each case starts a fresh container bound only to 127.0.0.1 and removes it afterwards.

The rapid set includes two negative controls. They deliver packages without the BaSyx writer profile and pass only when exact recovery fails as expected. A pass there confirms the mismatch is detected.

The full run adds 144 cases across 72 guides, including 16 cases for eight guides with omitted definitions in JSON and XML AASX. Some guides omit definitions, and the default requirement rejects missing definitions. Those guides are tested with a reader-only requirement instead. These cases check acceptance and exact restoration only. They do not assert a raw mismatch and do not claim every guide is complete.

#### Limitations

- File recovery is checked file by file. The `movedFiles` and `verifiedFiles` counts in the report show the results.
- There is no remote audit, authentication or atomic server snapshot.
- The output directory must already exist and the destination must be new.
- XML differences outside the uniquely matched named groups described above block recovery. List positions must match exactly.

### Compare the two local receivers

Run the same twelve [Phase A cases](../planning/11-phase-a.md) against
[FA³ST Service 2.0.0](https://github.com/FraunhoferIOSB/FAAAST-Service/releases/tag/v2.0.0).
BaSyx accepts the upload over its HTTP API. FA³ST reads the AASX at startup.
This exercise checks what each service returns after one import per fresh
instance. It cannot establish multi-package behaviour or buyer acceptance.

The FA³ST test uses the Linux ARM64 image below. It requires a local Docker
engine, the repository test dependencies and a trusted local Studio Web image
built from the reviewed code. Use the full image ID from your verified build
or [candidate receipt](studio-candidate.md). The test checks the image labels
to catch selection mistakes. Labels alone cannot establish trust.

```sh
docker pull --platform=linux/arm64 fraunhoferiosb/faaast-service@sha256:143ca6b7579852ed0ff2316cec71b3860e9f0ee33533d6a1e4b7609cae405be9
export STUDIO_TEST_VERIFIER_IMAGE="${APPROVED_IMAGE_ID:?Set the local sha256 image ID first}"
STUDIO_TEST_LOCAL_FAAAST=1 PYTHONPATH=backend python -m pytest -q \
  -o junit_family=legacy --junitxml=faaast.xml backend/tests/qualify_faaast.py
```

With the pinned BaSyx image also present, run the two pilot suites together
and retain the per-case `trial` properties in the test report.

```sh
STUDIO_TEST_LOCAL_FAAAST=1 STUDIO_TEST_LOCAL_BASYX=1 STUDIO_TEST_PILOT=1 \
  PYTHONPATH=backend python -m pytest -q -o junit_family=legacy \
  --junitxml=receivers.xml backend/tests/qualify_faaast.py \
  backend/tests/qualify_basyx.py::test_pilot
```

To replay local synthetic browser downloads, set
`STUDIO_TEST_PILOT_DOWNLOADS` to the directory containing all twelve sets of
`P01.request.json`, `P01.aasx`, `P01.buyer.zip` through P12. Each request and
product must match the pinned example. Both tests inspect the enclosed order
against the original before allowing the package into the receiver.
Keep real orders out of this lab.

Each FA³ST instance runs without external networking or a published port.
A separate read-only verifier joins that network namespace and contacts the
[HTTP endpoint](https://faaast-service.readthedocs.io/en/latest/interfaces/endpoint.html)
on loopback at `/api/v3.1`. It explicitly requests embedded Blob values during
submodel retrieval. Plain HTTP is confined to the isolated test. Both
containers run unprivileged with read-only input mounts. The service reports
that AAS4j constraint checks are unavailable. Studio separately checks the
source and reconstructed products with its independent reader.

Compare the following results before deciding which changes a buyer can allow.

- The FA³ST test checks the complete sets of shell, submodel and concept identifiers.
  Missing, duplicate, extra or incomplete results fail the run.
- Both tests compare the returned records and verify every file against the
  original bytes and media type. Check `rawExact` first. The
  `restoredExact` flag measures the result after permitted reconstruction.
- The FA³ST regression limits allow no path moves or restored qualifier
  defaults. JSON must match directly. The six XML examples allow only bounded
  changes to named child order. Positions in a submodel element list must match.
- Both tests rebuild the entire AASX and require its original digest. Agree on
  any permitted recovery with the buyer before starting a site trial.

### Check the pinned AASX Server derivative

This check runs a local derivative of the [upstream Eclipse AASX Server](https://github.com/eclipse-aaspe/server/tree/b092dbed87d6dcb38a77d9b972d49f270e3bc0a9). The results apply only to the modified build. See `interop/aasx-server/README.md` for build and test instructions. With SQLite, the check covers startup and full GET only.

The standard P-402, expanded P-402 and Loopline returned 37, 136 and 199 records respectively in each of JSON and XML. All 744 matched before any recovery, including child order and semantic key types. The run also passed 18 attachment checks. Four P-402 and two Loopline binaries were rebuilt and inspected. A separate check inspected the same Loopline JSON package under the AAS 3.0 buyer order.

BaSyx qualification produced 151 results. Of these, 89 matched before recovery and 62 required strict restoration. Neither suite makes claims about external deployments. AASX Package Explorer remains untested.

#### Full AASX Server run

Each import started the modified AASX Server with a fresh SQLite 3.55.0 database. The run made 295 imports covering 200 distinct binaries in isolated receivers. All 17,967 records matched before recovery, 22 file checks passed, and the original and rebuilt packages were byte-identical. The standalone buyer checked all 295 results on macOS and on Linux with networking disabled.

Coverage spans 72 guide releases in JSON and XML through both the default and BaSyx explicit-order writers, plus four P-402 packages and three Loopline orders. Eight releases lack some required definitions. The original checks refused those exports. For 16 cases per writer, a separate synthetic buyer required only the reader check. These local results leave AASX Package Explorer, PostgreSQL, external partners and production deployments unverified.

[Per-package results and both digests](studio-aasx-server-2026-12-20.csv)

### A receiver you name

**This command writes data and leaves it there.** Use a fresh, isolated receiver you are authorized to discard. The tool does not delete records, lock a server against concurrent writes or prove which product or version is installed. Supply a public, accurate version label.

```bash
PYTHONPATH=backend python backend/scripts/studio_interop.py receiver \
    --tier stock --url http://127.0.0.1:8081 \
    --receiver "image name and digest" --authorized-disposable
```

1. The probe checks every reviewed shell, submodel and concept description by ID. Only HTTP 404 on **every** lookup permits an upload. An existing record or uncertain absence stops that attempt as `not comparable` and causes a failing exit. Use a receiver where 404 means the ID is absent.
2. It posts the fictional package to `/upload` in form field `file`. A 2xx response permits read-back. If the upload response is lost, a write may still be pending. Inspect or reset the disposable target before starting another run.
3. It reads each record by ID, checks the returned ID, walks paginated listings and fetches the referenced file through the submodel's attachment route. Blobs are read inline. Only the reviewed product is compared. Other listed IDs are counted separately. Incomplete listings, wrong IDs, missing bytes and changed data cannot pass just because the upload succeeded.

The receiver reader rejects duplicate JSON keys and nonstandard numeric constants such as `NaN` and `Infinity`, including in otherwise unused listing metadata. A malformed page leaves the listing incomplete even if every individual record matches.

The receiver default is a single JSON package. To check XML, use `--format aasx-xml` against another fresh instance. The two formats share concept description IDs even if a different seed is used. Repeating `--format` against the same receiver can therefore stop at the second preflight. If a probe fails, including a lost upload response or a deadline, the command marks later formats as unattempted and makes no more requests. This uses the normal equivalence check. The stricter `--exact` option affects the exit status after the probes.

- `--authorized-disposable` is required. `stock` and `patched` are loopback only and bypass proxies. `patched` requires a public description in `--patch-note`.
- `live` requires `--allow-remote` and HTTPS. The initial local lookup must succeed and return only nonlocal addresses. Loopback, unspecified, link-local, multicast, locally bound addresses and localhost names are refused. This check does not pin DNS results or control the route a configured proxy takes. Use a trusted endpoint and network.
- The base URL takes no credentials, query or fragment. Use a plain unencoded absolute path with a single leading slash for `--upload-path` and a simple name for `--upload-field`. Requests keep the selected origin. Redirects are refused.
- For optional authentication, pass the **name** of an environment variable with `--authorization-env`. Use a shell variable name such as `STUDIO_AUTHORIZATION`. Empty or invalid names stop the probe before contact. Its complete header value must be nonblank Latin-1 text without control characters. Keep credentials out of the command, labels and patch notes.
- `--timeout` sets a shared budget in seconds per format (default 30). Requests use the remaining budget and the probe checks it between reads. DNS and a blocking system call can outlast the deadline. The probe accepts at most 64 MiB per response, 128 MiB total per attempt and 1,000 pages per listing. It reads one extra byte to detect overflow. Each log entry counts bytes charged against the total budget, including the overflow byte while budget remains. An oversized response is discarded and recorded with status zero and an error.
- The probe decodes up to 8 MiB of JSON in total per attempt. Before building comparison tables it checks retrieved records against 100,000 values, 64 levels and a path budget. Each record and each ordinary product has a limit of 4,194,304 estimated path characters, counting repeated parent keys and element names. An aggregate budget of 5,242,880, chosen before any network request, applies only when the locally reviewed reference itself exceeds the ordinary budget. Readback and the probe share this rule, with unchanged depth, value and byte caps. Exceeding these tool limits ends the comparison without a result. These limits apply to the fictional probe and do not define AAS validity. The JSON byte budget applies before decoding and the comparison limits to decoded data. Peak process memory can be considerably higher than the input size.

Reports include the seed, software and machine specifications, digest, supplied labels, loopback authority and request status, size and timing where available. Positions can reveal the fictional product's record IDs and element paths. The report lists up to 20 examples per group, with counts for the full comparison. It omits record payloads, unrecognized receiver field names, credentials, the remote address, custom upload path, query strings and pagination cursors. The `authorization_sent` flag confirms that a request with the configured header received an HTTP response. A transport failure can leave transmission uncertain. Keep credentials and site names out of labels and review those labels before sharing.

### Scope of the evidence

The offline tests use an in-memory stand-in on an ephemeral loopback port. They simulate missing and changed fields, altered attachments, ambiguous responses, incomplete lists, pre-existing records, proxy settings and redirects. A stand-in tests the probe itself. No stock, patched or live server was measured for this page. The [earlier receiver observations](../features/supplier-studio.md#what-two-receiving-systems-returned) used separate tooling.

## Results of 20 December 2026

This run checked the measurement tools. The application code was identical in the baseline (`8a99ffea2810`) and the benchmark revision (`79147dfd9186`). All 29 workloads returned the same checked results on both sides. All median differences stayed inside the noise band. This establishes a local reference for future changes. It provides no evidence of a speedup.

The host was an Apple M4 Max with 14 logical CPUs and 36 GiB of memory running Darwin 27.2.0 on arm64. The runtimes were CPython 3.11.13 and Node 25.7.0. The seed was `20261218`. The service used FastAPI 0.141.1 and HTTPX 0.28.1.

The [raw timing samples](studio-benchmark-2026-12-20.csv) contain 3,285 checked repetitions, including the two standalone runs. None failed. Each row represents one workload in one run. Blank cells after the last sample are unused. The tables give milliseconds from the matched runs only. The standalone service run reached 246.5 MiB in process memory. Its largest traced Python allocation peak was 25.4 MiB for the 50-product batch. The two memory measures cover different scopes.

### Studio service

Each side ran three times in alternating order. Two warm-ups preceded 15 measured repetitions of each workload in each run, giving 45 samples per side. The 50-product review took about 1.11 seconds at the median. For the three single-product reviews, the size fields distinguish the buyer requirement and attachment count. All three reviews invoked BaSyx. Measure the tail again under the intended load before setting a response-time target.

| Workload | Base median | Base p95 | Candidate median | Candidate p95 | Median comparison |
| --- | ---: | ---: | ---: | ---: | --- |
| `health` | 1.005 | 1.110 | 0.999 | 1.084 | within noise |
| `quick-starts` | 1.506 | 1.741 | 1.512 | 1.727 | within noise |
| `catalogue` | 1.013 | 1.053 | 1.019 | 1.087 | within noise |
| `requirement-fields` | 1.535 | 1.599 | 1.557 | 1.621 | within noise |
| `review-product` | 20.877 | 41.232 | 20.740 | 42.997 | within noise |
| `review-product-reader` | 21.101 | 41.736 | 20.919 | 43.565 | within noise |
| `review-product-xml` | 26.968 | 50.233 | 26.597 | 49.661 | within noise |
| `requirements-validate-8` | 1.765 | 2.138 | 1.738 | 1.858 | within noise |
| `requirements-evaluate-8` | 22.086 | 44.266 | 21.828 | 43.020 | within noise |
| `requirements-validate-24` | 1.899 | 2.254 | 1.855 | 2.390 | within noise |
| `requirements-evaluate-24` | 22.348 | 43.539 | 22.136 | 44.013 | within noise |
| `review-batch-10` | 225.448 | 239.343 | 223.936 | 228.999 | within noise |
| `review-batch-50` | 1115.467 | 1161.521 | 1113.966 | 1249.776 | within noise |
| `deliver` | 21.538 | 46.315 | 21.287 | 44.178 | within noise |
| `open-aasx` | 7.295 | 7.740 | 7.247 | 7.457 | within noise |
| `open-delivery` | 7.536 | 29.236 | 7.354 | 7.613 | within noise |
| `inspect` | 16.727 | 40.095 | 16.431 | 37.595 | within noise |

### Browser code in Node

Each side ran twice in AB, BA order. Three warm-ups preceded 25 measured repetitions per workload in each run, giving 50 samples per side. The catalogue contained 235 release rows and 77 guide choices. The larger list contained 1,000 products. Rendering and user interaction need separate browser measurements.

| Workload | Base median | Base p95 | Candidate median | Candidate p95 | Median comparison |
| --- | ---: | ---: | ---: | ---: | --- |
| `edit-create-product` | 1.555 | 1.604 | 1.572 | 1.615 | within noise |
| `edit-duplicate-product` | 0.707 | 0.745 | 0.716 | 0.753 | within noise |
| `edit-compare-versions` | 1.358 | 1.417 | 1.354 | 1.664 | within noise |
| `index-catalogue` | 0.898 | 0.958 | 0.888 | 1.046 | within noise |
| `search-catalogue` | 0.354 | 0.449 | 0.351 | 0.442 | within noise |
| `search-guides` | 0.777 | 0.882 | 0.773 | 0.876 | within noise |
| `validate-product-list-100` | 0.561 | 0.597 | 0.566 | 0.589 | within noise |
| `index-product-list-100` | 0.797 | 0.933 | 0.809 | 0.948 | within noise |
| `search-product-list-100` | 0.023 | 0.030 | 0.023 | 0.028 | within noise |
| `validate-product-list-1000` | 4.649 | 5.941 | 4.748 | 5.802 | within noise |
| `index-product-list-1000` | 6.613 | 6.934 | 6.664 | 6.879 | within noise |
| `search-product-list-1000` | 0.151 | 0.168 | 0.152 | 0.172 | within noise |

### Package read-back

For each AASX encoding, Studio and BaSyx Python 2.1.0 read the same package bytes. Studio returned all 37 model records exactly. In both formats BaSyx returned 36 exact records and one equivalent submodel. It omitted the explicit `kind` value `Instance`. The strict `--exact` run exited with 1 on this difference, as intended.

Both readers preserved the 38 identifiers, 189 reference positions, 61 semantic positions and one embedded file digest in this synthetic product. This evidence covers the local readers only.
