# Phase A · First supported web handoff

**Decision pending.** This is a proposed pilot for one organisation that operates
Supplier Studio over HTTPS. Its buyer creates a versioned request and retains the
original. A supplier author produces the delivery. A buyer inspector verifies the
ZIP against the original on a clean installation and imports it into an agreed
receiver. The owner approves the exact products, roles and receiver before field use.
Current evidence supports a laboratory evaluation (TRL 4) for the integrated system.

## A1 · Release boundary

| Product | Exact guide in the buyer's v2 request | Required evidence |
|---|---|---|
| Digital Nameplate | `02006`, version `4.0` | Unique asset, shell and submodel identifiers, serial number, address, marking and attachment |
| Technical Data | `02003`, version `2.0.4` | Manufacturer product code, classification, properties, units and image |
| Handover Documentation | `02004@2.0.4`, version `2.0.4` | Document reference, classification, language, revision and attached bytes |

Use AAS 3.1, with JSON or XML inside AASX, delivered in a buyer ZIP.
The two quick starts use short guide keys. Bare `02004` selects 2.0.3 and
cannot substitute for the 2.0.4 patch. Record the guide release hash in the
order. Keep the buyer's bytes independently and compare both the product
and the attachment digests. A checksum identifies bytes. Establish the
sender and the authority to accept an order outside the ZIP.

This scope excludes Classic authoring, cloud extraction, connected equipment,
external dataspace transfer, commercial dictionaries, hosted multi-tenancy and
other formats or templates from the first support commitment. They keep their
own [dataspace](08-dataspace-qualification.md) and
[dictionary](10-dictionary-qualification.md) qualification work. The product
may offer additional choices. The support list is narrower than the catalogue.
A successful synthetic ZIP probe for a template does not qualify a buyer, a
specific product, a regulatory claim or any third-party implementation.

Use the [managed web deployment and recovery guide](../reference/managed-studio.md) for gates A3, A5 and A6.
The [two-worker rehearsal](../reference/managed-studio.md#test-a-local-cluster-and-recover-the-service) checks ingress, egress, readiness during replacement, rollback and cold recovery.
Use the [private candidate procedure](../reference/studio-candidate.md) for A4.

## Acceptance record

Open a restricted record per candidate and site. Store only redacted results and
references in the review. Put private order bytes, credentials, personal data and
licensed dictionaries in the operator's approved storage. Give the primary and
second maintainer independent access to the release procedure.

| Gate | Owner | Evidence required to close |
|---|---|---|
| A1 · Scope | Product owner and buyer | Named site and owner, rights to samples, approved version matrix, receiver vendor/build and settings, expected business values, support terms and exclusions |
| A2 · Handoff | Buyer and integration lead | Three pins × two fill profiles × two encodings, six negative controls in both encodings, clean independent verifier and receiver comparison including every file. Resolve every difference. |
| A3 · Deployment | Platform and identity owners | Two clean installations using immutable images, private administration, TLS, managed secrets, role refusals, key rotation, private monitoring and tested recovery |
| A4 · Release | Release lead and second maintainer | Approved version and notices, protected immutable publication, verified provenance, signatures, SBOM, source, image and verifier. An independent installer upgrades and rolls back. |
| A5 · Usability | Design lead and users | Issue, author and inspect in English and German. At least eight of ten first-time users complete an unaided valid nameplate. Test keyboard, screen reader, zoom, local storage loss and recovery. |
| A6 · Service | Service owner and buyer | Accept load and recovery results on the named installation. Review security and distribution, close high and critical issues, appoint on-call cover and obtain written acceptance. |

Use the [bilingual first-use protocol](12-user-trial.md) to score A5 independently of the browser automation.

Use the [support and incident record](../reference/studio-support.md) for the interface policy, compatibility matrix, response times and escalation exercise.

### Operating targets for agreement

Use 25 concurrent users for eight hours on the same candidate, with agreed
P-402 payloads. Record the client location, resources, arrival pattern, request
count and failures. The proposed p95 for review is at most 2 s and the service
error rate is below 0.5%. There must be no silent data loss. Confirm a recovery
time of at most 4 hours and a recovery point of at most 15 minutes for server
state. Browser drafts are local to the device. Back up work before clearing
storage, moving device or changing versions. Keep approved copies of original
requests and accepted deliveries outside the browser.

### Stop and recover

Suspend the affected route after an incorrect approval, unapproved access,
missing bytes, an unexplained receiver difference or a failed recovery.
Preserve the exact inputs, candidate digest and redacted events under the site's
retention rules. Restore the last accepted image and compatible configuration.
Reopen an exported draft on a clean profile, re-inspect a retained delivery
against the buyer's original and run the refusal cases. The owner must approve
resumption. Record the elapsed outage, the newest recoverable record and any loss.

Use the [request recovery drill](../reference/managed-studio.md#recover-restricted-request-records)
to match the restored event log against independent gateway observations. The
site must also measure backup retrieval and recovery of the identity service.

## Path to operational evidence

Lab exercises can establish repeatability. A partner-controlled demonstration in
a relevant environment, followed by operational trials, qualification and
sustained use, supplies the evidence for higher readiness levels. Assess each
deployment and integration separately. Follow the [operating trial plan](08-dataspace-qualification.md)
for the integrated dataspace workflow. Use the [site review](13-site-review.md)
to reconcile signed exports from independent participants. Do not extrapolate its results from a
self-hosted file handoff or add up test counts to assign a TRL.

## A2 · Reproduce the laboratory matrix

From the repository root with backend and build dependencies installed, choose
fresh output directories outside the source tree. Use the reviewed
`basyx-java-explicit-order` writer profile consistently. These examples use
three synthetic v2 orders, with separate expected values for technical data.

```sh
work=$(mktemp -d)
export PYTHONPATH=backend
python -m pytest -q backend/tests/test_studio_pilot.py
python -m tests.studio_pilot "$work/pilot"
python -m tests.studio_battery "$work/battery"
python -m build --outdir "$work/dist"
python -m venv "$work/buyer"
"$work/buyer/bin/python" -m pip install "$work"/dist/idta_smt-*.whl
"$work/buyer/bin/python" -m pip check
python backend/scripts/check_installed_verifier.py "$work/buyer" "$work/battery" --pilot "$work/pilot"
```

Install the [pinned Java receiver](../reference/benchmarks-interoperability.md#repeat-the-local-basyx-check)
on an isolated local Docker engine first. Each test opens its own temporary
receiver on loopback and removes that container afterwards.

```sh
STUDIO_TEST_LOCAL_BASYX=1 STUDIO_TEST_PILOT=1 PYTHONPATH=backend python -m pytest -q -s backend/tests/qualify_basyx.py -k test_pilot
```

The [second receiver exercise](../reference/benchmarks-interoperability.md#compare-the-two-local-receivers)
uses the same pinned downloads with a fresh FA³ST instance for each case.
Record direct equality and verified reconstruction separately for both receivers.

| Cases | What they exercise |
|---|---|
| P01–P04 | Digital Nameplate with address, serial, marking and embedded SVG |
| P05–P08 | Technical Data with product identifier, classification, test image and separately agreed 6 bar |
| P09–P12 | Handover Documentation with document identifier, language, revision and attached PDF |
| N01–N03 | A different valid enclosed order, a reserved product identifier, a missing attachment |
| N04–N06 | Wrong guide patch, substituted unit and required reader unavailable, then restored |

Each group of four covers required and expanded fields in JSON, then XML.
Expanded cases include optional fields and repeated entries. Both profiles use
buyer-required fields even where the template makes them optional. Each case
restores a draft, edits a business value, delivers the reviewed bytes, reopens
the ZIP and inspects it against the separately retained request. Run all six
negative cases in both encodings. A supplier-specified unit needs the
[separate buyer quantity comparison](../reference/offline-inspection.md#additional-check-for-agreed-quantities).
The controls include a generic inspection that passes a wrong unit before the
quantity agreement rejects it. For technical orders with agreed measurements,
require the [combined browser inspection](../reference/offline-inspection.md#use-the-same-agreement-in-the-browser)
or both independent command-line comparisons. A general inspection alone
cannot qualify these orders.

On 26 December 2026 the stock BaSyx Java 26.04 image returned 400 of 412
records exactly as supplied. No package was raw-exact. Its file paths changed
and some named XML children returned in a different order. The existing
read-back procedure verified 16 files, recovered all 412 records and rebuilt
all twelve packages with their original SHA-256 values. Their digests matched
the separately installed verifier. Retain the raw counts and re-run this check
on every receiver upgrade. The buyer must approve any permitted recovery.

Use the [countersigned file procedure](14-file-receipts.md) when recording
an accepted order. The receiver operator and buyer sign separate statements.
Preserve refusals and pending orders in the independent register.

### Repeat the twelve deliveries through managed Studio

Use an isolated engine with the pinned PostgreSQL, Keycloak and Java receiver
images and a verified local Studio image in `$IMAGE`. Install the browser
and gateway test dependencies in the
[managed rehearsal](../reference/managed-studio.md#repeat-the-local-rehearsal).
Use the battery and buyer environment from the commands above. Keep the
outputs private, even for this synthetic matrix.

```sh
PYTHONPATH=backend python deploy/studio/qa/managed_pilot.py \
  --image "$IMAGE" --buyer-python "$work/buyer/bin/python" \
  --buyer-wheel "$work"/dist/idta_smt-*.whl \
  --output "$work/browser.json" --save-synthetic "$work/downloads"
PYTHONPATH=backend python backend/scripts/check_installed_verifier.py \
  "$work/buyer" "$work/battery" --pilot "$work/downloads"
STUDIO_TEST_LOCAL_BASYX=1 STUDIO_TEST_PILOT=1 \
  STUDIO_TEST_PILOT_DOWNLOADS="$work/downloads" PYTHONPATH=backend \
  python -m pytest -q -s backend/tests/qualify_basyx.py -k test_pilot
```

The issuer submits each of the six distinct requests through the issue API.
The two fill levels share an order. For the four technical cases the buyer
also prepares the agreement in Studio, in English or German. Each original
request is checked before entry. There must be no HTTP requests during
editing, review or download. The downloaded bytes must equal the independent
fixture. Use this file in both inspections. The matrix checks 40 states of
the issuer dialog and 48 states of the inspector dialog at two viewport
sizes in total, including validation failures and changed units.

In a clean browser profile, an author
restores a deliberately unfinished synthetic draft and edits the postal code,
order code or document version. The author reviews the default export, enables
the explicit order profile and downloads a ZIP. A different user supplies
the original separately and inspects the exact download. The buyer's isolated
installation rechecks the ZIP and the bare AASX. It checks every shared
inspection field except the time of each inspection. The browser must also
report that the buyer selected a file. A changed order must fail for every
case and changed units must fail for all four technical cases. In each
technical case, also download a product with a deliberately changed unit.
Compare the browser's combined records with the installed wheel for both
products. The wrong unit must block the delivery even if ordinary inspection
passes.

With `--buyer-wheel`, the receipt check also compares the installed package
and guide files against the separately built wheel. It independently opens
each delivery and checks the order, ZIP, product, file count and any agreed
quantities. Preserve the resulting `receiptInputs` together with the wheel
digest. This step neither signs an order nor records a buyer decision.

The test pins the order and product SHA-256 values and file counts in
`backend/tests/fixtures/phase-a/expected.json`. Changes to the fixtures,
profile or writer need independent review and a new receiver replay before
updating those values. Only the exact synthetic orders and products can enter
this replay. For a real buyer, obtain permission, record the buyer's own
acceptance criteria and use their controlled process. This automation measures
neither first-use performance nor industrial acceptance.
