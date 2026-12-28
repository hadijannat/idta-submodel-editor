# Countersign an individual Studio file handoff

The receiver operator records a read-back. The buyer checks the actual ZIP
against its independently retained request before signing a decision. A
separate reviewer repeats the inspection and records the first verified
receipt against the order. The register keeps a repeat from counting twice.

This optional procedure covers successful single-product file handoffs in
the [three-guide pilot](11-phase-a.md#a1-release-boundary). It requires AAS
3.1 and JSON or XML inside AASX. Technical Data always requires a separate
quantity agreement in this profile. It uses the local BaSyx Java read-back
format. It cannot certify a receiver, prove the truth of an operator's
statement or establish a dataspace transfer. The connector has its own
[receipt protocol](08-dataspace-qualification.md).

If any check fails or the buyer disagrees with a result, stop. Keep the
original, the failed output and the business rejection in the private
register. Report pending, missing and rejected orders in the operating
review. Never issue an acceptance to complete a test.

## Agree on a policy outside the delivery

Use one independently approved `plan.json` per order and transfer. An
authority separate from the sender confirms the exact plan digest to each
reviewer. Check the identities, key custody, scope, validity and revocation
status independently. Use different Ed25519 keys for the supplier, receiver
operator and buyer. Keep the signing keys under separate control. A key
included in a ZIP or a signer name in a receipt grants no authority.

The template below is deliberately incomplete. Empty strings require values.
Set the evidence class to `field` only for an authorised operational record.
All lab commands below use `--synthetic`. Remove that flag only for an
independently approved field plan. Mixing the two classes fails.

```json
{
  "fileReceipt": 1,
  "evidenceClass": "synthetic",
  "site": "S03",
  "sitePlanSha256": "",
  "orderKey": "",
  "transferKey": "",
  "releaseSha256": "",
  "profileSha256": "",
  "revisionSha256": "",
  "receiverSha256": "",
  "originalSha256": "",
  "deliverySha256": "",
  "productSha256": "",
  "verifierWheelSha256": "",
  "agreementSha256": null,
  "validFromUTC": "",
  "validUntilUTC": "",
  "recoveryLimits": {
    "changedRecords": 0,
    "movedFiles": 0,
    "alignedNamedArrays": 0,
    "restoredQualifierDefaults": 0
  },
  "publicKeys": {"operator": "", "buyer": "", "supplier": ""}
}
```

* Agree on the [site plan](13-site-review.md) before the observation period.
  Record the digest of that exact file in `sitePlanSha256`. Compare it with
  the independent site approval at every step. The site, release, profile,
  evidence class and three order signers must match. The order's validity
  must fit between the site's start and its final receipt deadline. If the
  scope changes, stop and retain the earlier evidence for separate review.
* Use unique, opaque 32-byte order and transfer keys as lowercase hexadecimal.
  An order keeps its key across retries. The register holds one first
  acceptance per order. A conflicting decision requires a separately reviewed
  correction procedure. Never replace the earlier evidence.
* Use lowercase SHA-256 values for the exact approved release, service
  profile, supplier source revision and receiver build. Use the same site
  code, release, profile and role keys in the operating plan. Bind each file
  separately, including the original order, buyer ZIP, product AASX and
  [offline verifier wheel](../reference/buyer-kit.md). Set the agreement
  digest when quantities are required. Obtain these values through the
  approved process instead of copying them from an unverified submission.
* Use UTC whole seconds with a final `Z`. The countersigning window must be
  positive and at most one day. The first verification of the signed buyer
  decision must complete within ten minutes of the buyer's check and within
  that window. The separate service deadline starts at the first attempt.
  An accepted order can still be late.
* Pin a single OpenSSH public key per role, with `ssh-ed25519`, a space
  and the key body, without a comment. Approve both receipt namespaces
  explicitly. A supplier key cannot authorise the buyer's receipt.
* Start with no transformations permitted. If the buyer agrees to a
  reconstruction, set explicit maximum counts for changed records, moved
  file references, realigned named arrays and restored qualifier defaults.
  These limits govern the comparison before restoration. The restored
  records, files, AASX digest and original request must always match. The
  tool refuses the MongoDB storage variant and bare UUID paths.

## Collect the receiver evidence

Use an approved source checkout for the scripts and a protected working
directory for each transaction. The register must be a separate private
directory with durable storage, working hard links and directory sync.
Use a POSIX host with Python 3.11 or later and OpenSSH with SSH signature
support. A process running in a container needs an operating-system user
entry. Keep the signed evidence, register and trusted installation read-only
to unauthorised actors. Prevent input changes during each operation.

In the commands below, `CASE` is the transaction directory and `PIN` is
its independently obtained order policy digest. `WINDOW` points to the
separate directory containing the approved site `plan.json`. `WINDOW_PIN`
is the site's independently confirmed plan digest. For a qualified routine
period, substitute `routine` for `pilot` throughout. The site plan is checked
before either role signs and again when recording a decision.
`ORIGINAL` and `TERMS` point to the
buyer's own files. `BUYER` is the absolute Python executable in a clean,
verified buyer environment. `WHEEL` is the approved project wheel and
`LEDGER` is the protected receipt register.

Place `plan.json`, `delivery.zip`, `readback.json` and `rebuilt.aasx` in
`CASE`. Collect the two read-back files directly from the approved receiver
procedure. The operator must compare the original observations, receiver
identity and configuration with the plan. To retain the read-back files in
the [twelve-order lab exercise](11-phase-a.md#repeat-the-twelve-deliveries-through-managed-studio),
create a separate empty directory and set
`STUDIO_TEST_PILOT_READBACK` to its absolute path for the Java pytest command.
Use the pinned browser downloads. A subdirectory per case holds the two files.

```sh
python3 deploy/studio/qa/file_receipt.py observe --synthetic \
  --site-plan pilot "$WINDOW" "$WINDOW_PIN" \
  --folder "$CASE" --plan-sha256 "$PIN"
```

Review `operator.json` and the underlying evidence. Only the authorised
operator signs this statement.

```sh
ssh-keygen -Y sign -f "$OPERATOR_KEY" -n idta-smt-file-operator-v1 "$CASE/operator.json"
```

## Inspect and sign at the buyer

These examples include agreed measurements. Omit the `--agreement` option
and its argument only when the approved plan explicitly has no agreement.
The check uses the independently verified installation in
[isolated Python mode](https://docs.python.org/3/using/cmdline.html#cmdoption-I).
It compares the installed package files and metadata with the approved wheel,
repeats inspection and checks attachment and record counts. This check depends
on a trustworthy host, interpreter, dependencies and inspection scripts.

```sh
python3 deploy/studio/qa/file_receipt.py prepare --synthetic \
  --site-plan pilot "$WINDOW" "$WINDOW_PIN" \
  --folder "$CASE" --plan-sha256 "$PIN" --original "$ORIGINAL" \
  --agreement "$TERMS" --python "$BUYER" --wheel "$WHEEL"
```

This creates an **unsigned proposal for acceptance**. Check the guide,
business values, attachment contents, quantities, operator evidence and all
permitted changes. Only the independent buyer signs after agreeing to accept.

```sh
ssh-keygen -Y sign -f "$BUYER_KEY" -n idta-smt-file-buyer-v1 "$CASE/buyer.json"
```

Keep each original file and its detached `.sig` file together. Transfer the
same signed bytes again after a lost acknowledgement. The
[OpenSSH signature namespaces](https://man.openbsd.org/ssh-keygen#Y)
separate the two roles from release and operating-window signatures.

## Record once and verify later

At the independent register, repeat the checks with the buyer's separately
confirmed original and the approved environment.

```sh
python3 deploy/studio/qa/file_receipt.py record --synthetic \
  --site-plan pilot "$WINDOW" "$WINDOW_PIN" \
  --folder "$CASE" --plan-sha256 "$PIN" --original "$ORIGINAL" \
  --agreement "$TERMS" --python "$BUYER" --wheel "$WHEEL" --ledger "$LEDGER"
```

Record within ten minutes of the buyer's check and before the policy closes.
The first valid record is written exclusively under the order key. A repeat
within both limits returns `already-recorded` with the original verification
time. A different receipt cannot replace it. Preserve this
register independently, back it up and reconcile it before reopening after
recovery. Retain the signed evidence separately. Local file permissions do
not prevent a storage administrator from altering a register.

Copy the returned `record` object into the buyer's
[operating export](13-site-review.md#prepare-and-sign-four-exports).
The receipt digest covers the exact signed `buyer.json` bytes. Its
contents bind the operator statement, plan, exact files, transfer, guide
and reader results. Keep earlier verification times in UTC and record every
retry in the supplier export.

Use `audit` for a read-only replay of a recorded decision, including after
the window expires. For an open period, use the same `--site-plan` arguments
as for `record`. After the final receipt deadline, replace them with
`--window` to check all four export signatures and this order's
identity, timing, receipt and product against the signed window.

```sh
python3 deploy/studio/qa/file_receipt.py audit --synthetic \
  --folder "$CASE" --plan-sha256 "$PIN" --original "$ORIGINAL" \
  --agreement "$TERMS" --python "$BUYER" --wheel "$WHEEL" --ledger "$LEDGER" \
  --window pilot "$WINDOW" "$WINDOW_PIN"
```

A matching record returns exit 0. Check `window.timely` separately. An invalid
file, signature, unapproved change or conflicting decision returns exit 2.
Review every accepted receipt. Run the full operating review separately for
missing orders, rejected transfers, coverage, recovery and joint acceptance.

## Audit an entire file window

Use this additional check when every acceptance in a pilot or routine window
comes from the file process above. Freeze a read-only copy of the complete
register for this window. Have a separate reviewer reconcile the approved
index against the external order register, including rejections and missing
transfers. Record the index digest independently. Never derive an approval
list solely from the submissions you received.

The following index template shows one acceptance. Complete the empty fields
with independent approvals. Site, receiver and verifier pins apply across
the whole period. Each order may impose stricter recovery limits.

```json
{
  "fileReview": 1,
  "evidenceClass": "synthetic",
  "sitePlanSha256": "",
  "receiverSha256": "",
  "verifierWheelSha256": "",
  "recoveryLimits": {
    "changedRecords": 0,
    "movedFiles": 0,
    "alignedNamedArrays": 0,
    "restoredQualifierDefaults": 0
  },
  "orders": [
    {"orderKey": "", "folder": "P01", "planSha256": ""}
  ]
}
```

* Add one entry for each signed acceptance. Keep every rejection, failure,
  missing receipt and retry in the operating exports. The checker uses
  the full registered order count to calculate the on-time rate.
* Each code starts with an uppercase ASCII letter. Use at most 63 uppercase
  letters, digits, hyphens or underscores. Use a unique order key, transfer
  key, code and policy digest for each acceptance.
* Put the complete transaction for `P01` in `$CASES/P01`. Keep the buyer's
  originals independently under `$ORIGINALS/P01.request.json` and, when
  agreed, `$ORIGINALS/P01.quantities.json`. Use the same convention for the
  remaining codes. Keep each transaction separate from the retained files.
* Set `LEDGER` to the dedicated snapshot of first acceptances. Its only
  entries must be the original files named by order key with the `.json`
  extension. Preserve the underlying register and each signed decision.
  Reconcile extra entries independently. Do not remove them to pass the check.
* Set `INDEX` and `INDEX_PIN` to the reviewer-approved index and its
  independently obtained digest. Select an unused private `REPORT` path
  outside all evidence directories.

```sh
python3 deploy/studio/qa/file_review.py --synthetic \
  --window pilot "$WINDOW" "$WINDOW_PIN" --index "$INDEX" "$INDEX_PIN" \
  --cases "$CASES" --originals "$ORIGINALS" --ledger "$LEDGER" \
  --python "$BUYER" --wheel "$WHEEL" --output "$REPORT"
```

The check verifies the four signed operating exports once. It then verifies
both signatures, the read-back and the installed buyer's inspection for
each accepted order. The eligible total, original timeliness and incident
findings survive the comparison. The report contains aggregate counts and
digests. Store it privately.

Exit 0 means the single window is ready for human review. Exit 1 preserves
a valid `hold` or `stop` report. Exit 2 means invalid evidence, an existing
output path or a failed check. Retain the previous evidence and investigate
before proceeding. Run the separate [joint site review](13-site-review.md)
for independent sites and later routine periods. A complete register alone
does not establish operational readiness.

## Compare the setup before sharing orders

The buyer and operator can check whether they have the same setup before a
trial starts. This optional comparison works for one site. It requires no
order data, signing keys, mounted services or observation window.

1. Agree on the site, the installed image index digest, the exact receiver
   build and the settings reference. Record separate references for the
   approved guide and order matrix, data rights, support terms and owners.
   Use short codes. Keep all personal and customer records in approved storage.
2. Each side prepares its own schema 1 workbook with the eight setup values.
   Use the blank workbook command below or a compatible offline form.
   Keep every other field empty in the buyer's agreed copy. Keep the two
   records separately. Verify that the approvals exist and cover this use.
3. Obtain each SHA-256 independently from its custodian. Recheck the
   installation, receiver and policy versions locally. From a trusted
   checkout, use Python 3.11 or later to compare the records.

~~~sh
python3 -I -S -B deploy/studio/qa/pilot_setup.py \
  --agreed "$BUYER_SETUP" "$BUYER_SETUP_SHA256" \
  --workbook "$WORKBOOK" "$WORKBOOK_SHA256"
~~~

The JSON output identifies missing or conflicting **field names**. Keep the
output private. The digests can identify the two records. Supplying the
same document twice cannot confirm independent agreement.

| Exit | Result | Next step |
|---|---|---|
| 0 | `aligned` | Check external permissions and signatories. Matching references alone grant no authority. |
| 1 | `incomplete` or `conflict` | Pause, resolve differences with both custodians and retain the prior record. |
| 2 | `invalid` | Check the two files, trusted digests, workbook version and blank observations in the agreed copy. |

Repeat with a new operator workbook digest after adding observations. This
comparison checks only the eight setup fields, including when observations
are present. Preserve failed attempts. A complete window needs the separate
reviewer scope and signed receipts described below.

## Reconcile a partner pilot workbook

Use this optional review for a pilot window with an approved case matrix.
It requires both an operator workbook and a separate reviewer scope.
Without these inputs, the window review above keeps its existing behavior.
The scope owner must confirm the assigned cases, receiver, settings, rights
and evidence references separately. Keep the references opaque and do not
include personal data, customer files, keys or access credentials.

Generate empty JSON templates in separate private directories. Use new paths.
The workbook uses schema 1 and revision `e60c559d511b2007`. All 173 fields are
strings, including numbers. An empty field records no observation.

```sh
umask 077
set -C
python3 deploy/studio/qa/pilot_matrix.py workbook > "$WORKBOOK"
python3 deploy/studio/qa/pilot_matrix.py scope > "$SCOPE"
```

The operator fills in the workbook. The reviewer prepares the scope from
independently approved records. Copying an operator's claims into the scope
cannot establish that they are correct. Preserve both originals and obtain
their SHA-256 digests through a trusted channel after completion.

* Set `evidenceClass` to `synthetic` for a rehearsal or `field` for field
  evidence. Set `sitePlanSha256` and `indexSha256` to the approved plan and
  accepted-order index digests. Both must match the inputs to this review.
* Fill in all eight `scope` labels and the corresponding workbook fields.
  Use the site code from the signed plan and the image index in
  `sha256:<64 lowercase hex characters>` form. The remaining labels identify
  the receiver build, settings, order matrix, rights, support and owner records.
* Reserve these folder names in the approved order index. For each group of
  four use required JSON, full JSON, required XML, then full XML. The reviewer
  must confirm the required and full profile assignments against the plans.

| Cases | Guide | Quantity terms |
| --- | --- | --- |
| P01–P04 | Digital Nameplate 02006, 4.0 | None |
| P05–P08 | Technical Data 02003, 2.0.4 | Separate signed-off agreement |
| P09–P12 | Handover Documentation 02004, 2.0.4 | None |

For every delivery enter the reviewer and evidence references. Use the
original request digest, product digest and rebuilt AASX digest from the
independently retained files. Each product must be unique. Two profiles of
one guide and encoding may share a request. Use `pass` and an empty recovery
field only for an unchanged transfer. If the receiver moved files, changed
records, aligned named arrays or restored qualifier defaults, enter
`recovered` and the buyer's recovery approval reference. Record a failure as
`fail`, including when the order never reached acceptance.

For N01 through N06, record separate JSON and XML results. These cover a
different enclosed request, a reserved identifier, a missing document, a
wrong guide patch, a changed unit and an unavailable required reader followed
by recovery. The reviewer records the original request SHA-256, evidence and
reviewer references in each `refusals` entry. A workbook decision of `pass`
means that the expected refusal and any required recovery were observed.
By default the command compares these twelve references. To check the
signed responses too, follow [the refusal procedure](#verify-the-twelve-refusal-controls).

```sh
python3 deploy/studio/qa/file_review.py --synthetic \
  --window pilot "$WINDOW" "$WINDOW_PIN" --index "$INDEX" "$INDEX_PIN" \
  --cases "$CASES" --originals "$ORIGINALS" --ledger "$LEDGER" \
  --python "$BUYER" --wheel "$WHEEL" --output "$NEW_REPORT" \
  --pilot-workbook "$WORKBOOK" "$WORKBOOK_PIN" \
  --pilot-scope "$SCOPE" "$SCOPE_PIN"
```

Omit `--synthetic` only for field evidence. A valid report includes a
`pilotMatrix` result. Missing observations or signed acceptances cause a
`hold`. Failures and contradictory evidence cause a `stop`. The command
retains the stricter of this result and the full signed window decision.
Additional orders, rejections and missed deadlines keep their original
denominators. A `review` result gives no credit for installation, release,
accessibility or operations. Those decisions still require separate evidence.

## Verify the twelve refusal controls

Use this optional, offline review for the three-guide pilot. The buyer and
operator each witness the same twelve controls. Both sign the same record.
An independent reviewer checks the saved service responses before relying
on any workbook reference. Controls never enter the order count.

Keep each exercise in an isolated test environment with approved data.
Test the reader outage only in an isolated copy. Keep the buyer's originals,
private observations and signing keys separate. Place private files on
access-controlled storage outside the checkout. Never put them into a
public archive or a GitHub action.

### Collect the observations

Use Python 3.11 or later and OpenSSH with SSH signature support. Start in
the directory containing `pilot_refusals.py`. Provide an independently
approved pilot directory `$PLAN_DIR` containing `plan.json`. Obtain its
SHA-256 as `$PLAN_PIN` separately. Confirm the site, exact image, release
profile, deployment, configuration, approved period and the four distinct
public keys with their owners. Use the same approved plan in the final
operating review. The early check can run before that period closes.

The commands below use the synthetic rehearsal class. Omit `--synthetic`
only for observations made under an independently approved field plan.
A rehearsal cannot become field evidence by changing the flag.

```sh
umask 077
set -C
python3 -I -B pilot_refusals.py template > "$PRIVATE/times.json"
```

Reserve separate empty directories `$ORIGINALS` and `$OBSERVATIONS`.
For each row use both `-JSON` and `-XML`. For example, `N01-XML`
identifies the XML control for Digital Nameplate. The buyer keeps the
exact original request as `$ORIGINALS/N01-XML.request.json`. This request
uses JSON in both encodings and specifies `aasx-json` or `aasx-xml`.
Use the approved required profile and the pinned guide revision.

| Row | Guide | Saved input and expected service result |
| --- | --- | --- |
| N01 | 02006 4.0 | Inspect the delivery ZIP. The enclosed request differs from the original. |
| N02 | 02006 4.0 | Review the JSON body. Reject the reserved asset identifier. |
| N03 | 02004 2.0.4 | Review the JSON body. Reject a missing referenced file. |
| N04 | 02004 2.0.4 | Review the JSON body. The supplied 2.0.3 patch does not fulfil the 2.0.4 request. |
| N05 | 02003 2.0.4 | Inspect quantities on the ZIP. Inspection succeeds and the independent quantity check rejects a changed unit. |
| N06 | 02003 2.0.4 | Inspect the ZIP with a required reader unavailable. Restore the reader, then inspect the same original and ZIP successfully. |

In `$OBSERVATIONS` use the full row code followed by each suffix.

* Save `.input` as the exact ZIP for N01, N05 and N06. For N02 through N04
  save the exact request body sent to the review endpoint. Keep the raw
  service response body in `.result.json`. Exclude HTTP headers, session
  state and authorization tokens. Do not copy a reformatted preview.
* For N05 keep the exact agreed quantity file as `.terms.json`.
* For N06 save the second inspection response as `.restored.json`.
  Recovery must retain the input, original, product, encoding and reader
  requirement. Preserve any failed attempts separately for review.
* Enter `observedUTC` in `times.json` when the response arrives. Use UTC
  with whole seconds and a final `Z`. Record `restoredUTC` for N06 only
  after the second response. Keep distinct seconds for these observations.
  Leave the recovery time empty and omit its file while recovery is pending.
  Set an entirely unrun case to JSON `null` and leave its observation
  files absent. An incomplete set stays on hold.

### Pair each refused product review with its request

For N02, N03 and N04 in both encodings, the product review service
returns `reviewInputSha256` when it refuses a product. This is the lowercase
SHA-256 of the exact JSON request body, including whitespace. It excludes
HTTP headers. Retain the original bytes at submission time. Reformatting
the JSON, even adding a newline, changes the digest. Successful product
reviews, batch and delivery responses, and HTTP errors use their existing
formats.

The reviewer checks every supplied digest against the saved input.
A mismatch, empty value or null stops the review even when the buyer and
operator signed the record. The digest helps detect a mix-up. It cannot
identify the server or prove that the control was actually run.

Older service responses lack this field. The default review lists those
cases in `unboundReviewInputs` for witness confirmation. Do not edit an
old response to add a digest. If the agreed pilot requires a digest for
all six responses, add `--require-review-inputs` to **each** preparation,
verification and final file review command below. Supply `--pilot-refusals`
for the final review. The option belongs to the reviewer, outside the
submitted record. It places missing digests on hold. Check that
`reviewInputsRequired` is true, `reviewInputsMatched` is 6 and
`unboundReviewInputs` is empty in the verified report. The draft and
the two signature formats remain unchanged.

### Prepare and sign the record

```sh
python3 -I -B pilot_refusals.py prepare --synthetic \
  --plan "$PLAN_DIR" "$PLAN_PIN" --originals "$ORIGINALS" \
  --timeline "$PRIVATE/times.json" --observations "$OBSERVATIONS" \
  > "$PRIVATE/refusals.json"
```

Review the status on standard error. Keep failed observations. The draft
contains hashes and observation times. It grants no approval. Each witness
must check the exact files, their meaning, the times and the site plan
against their own records before signing. Keep the independent private
keys with their owners. Run each command separately on the respective
owner's machine with an independently checked copy of `refusals.json`.

```sh
ssh-keygen -Y sign -f "$BUYER_KEY" -n idta-smt-pilot-refusals-buyer-v1 - \
  < refusals.json > buyer.sig
```

```sh
ssh-keygen -Y sign -f "$OPERATOR_KEY" -n idta-smt-pilot-refusals-operator-v1 - \
  < refusals.json > operator.sig
```

In a fresh private directory `$SIGNED` place copies of all observation
files, `refusals.json`, `buyer.sig` and `operator.sig`. Keep the timeline,
plan, originals and reports outside that directory. Obtain `$RECORD_PIN`,
the SHA-256 of the exact signed JSON bytes, from an independent custodian.
Never rely on a key or digest supplied only by the submitted directory.

```sh
python3 -I -B pilot_refusals.py verify --synthetic \
  --plan "$PLAN_DIR" "$PLAN_PIN" --originals "$ORIGINALS" \
  --pilot-refusals "$SIGNED" "$RECORD_PIN"
```

Exit 0 means the record is ready for human review. Exit 1 means `hold`
for missing evidence or `stop` for a conflict. Exit 2 means the submitted
evidence could not be verified. Preserve the record and investigate. Do
not replace an earlier failure with a later success.

### Reconcile with the workbook

For each signed case use its `originalSha256` in the original field. Put
`sha256:` followed by the case's `resultSha256` in its evidence field
in both the workbook and the independently approved scope. Record the
actual reviewer reference. During the final `file_review.py` check supply
`--pilot-refusals "$SIGNED" "$RECORD_PIN"` alongside `--pilot-workbook`
and `--pilot-scope`. Check for `pilotRefusals`, `workbookCompared` set
to true, 12 matches, both recoveries and the final operating decision.
The stricter result governs. Without that option the refusal references
receive only a manual comparison.

The tool verifies the signatures, file hashes, time bounds and specific
response fields. It never executes a delivery, extracts the ZIP or
repeats a reader outage. Witnesses must confirm the exact failure cause
and check any request and response pairing without a service digest.
Check the original observations, unmodified environment,
independence of the witnesses, authorization to use the data and any
unexpected approvals separately. A verified record alone grants no field
credit, release approval or technology readiness level.
