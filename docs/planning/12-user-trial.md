# First use and accessibility

Use this exercise for the [Phase A usability decision](11-phase-a.md#acceptance-record).
It measures whether a first-time supplier can correct an example, apply a buyer's
request and deliver a valid nameplate unaided. Creating a nameplate from a blank
form is a separate task. Keep the two results separate.

Open `deploy/studio/qa/p402.study.html` from a reviewed local checkout. Use **Save record** before leaving the page. It
keeps observations in memory until you save them. Use codes that refer to
the approved study store. Avoid names, account IDs and personal details.

## Before observing anyone

1. Record the candidate digest, browser, operating system, locale, accessibility
   settings, trial date and independent verifier version in an approved location.
   Agree the ten first-use slots and a stopping rule in advance. Include English
   and German. Use separate synthetic accounts for author, issuer and inspector.
2. Obtain consent through the responsible organisation. Keep names, recordings,
   credentials and personal information out of test reports. A participant may
   stop at any point. Honour withdrawals according to the agreed study procedure.
3. Give each author a fresh, signed-in, disposable browser profile. Confirm that
   the service is working before the attempt. Provide a copy of
   `deploy/studio/qa/p402.request.json` through the usual order channel. Retain
   the original separately for inspection. This request is for the built-in
   example. It differs from the integration orders P01–P04.
4. Rehearse the complete task once on the same candidate. Confirm the reference
   result below. Exclude that rehearsal from the ten first-use observations.
   Freeze the brief, expected values, versions, access arrangements and
   evidence procedure before the first scored attempt.

## Participant brief

Read one version only. Supply the order file without showing the moderator notes.

**English**

> You are delivering a digital nameplate for our example pump P-402. The postal
> code is 52062. Keep the supplied serial number SN-00402 and both attached
> files. Use the buyer request you received. Give the buyer a ZIP they can
> inspect against their original order. Tell us when you are finished, or if
> you decide to stop.

**Deutsch**

> Sie liefern ein digitales Typenschild für unsere Beispielpumpe P-402.
> Die Postleitzahl lautet 52062. Behalten Sie die Seriennummer SN-00402
> und beide angehängten Dateien bei. Verwenden Sie die erhaltene Kundenanfrage.
> Übergeben Sie dem Kunden eine ZIP-Datei, die er anhand seiner ursprünglichen
> Anfrage prüfen kann. Sagen Sie uns, wenn Sie fertig sind oder aufhören möchten.

## Scoring and independent inspection

Record a study slot, locale, elapsed time, assistance, delivered file, evidence
reference and blocking issues. Keep files and detailed observations in the
approved study store. Count time from the end of the brief to handoff or stop.
Built-in help and the participant's usual assistive technology are allowed.
Direct navigation hints, a demonstration or a takeover count as assistance.
Start troubleshooting only after recording the unaided result. Retain failed
attempts in the denominator. Record any infrastructure interruption separately.

From the repository root, use a separately installed, verified
[buyer wheel](../reference/offline-inspection.md). Run the following in a
restricted local test directory or point the paths at that directory.

```sh
python deploy/studio/qa/first_use.py \
  --buyer-python verifier/bin/python \
  --delivery results/01.buyer.zip \
  --output results/01.observation.json
```

| Result | Moderator decision |
| --- | --- |
| `reference-match` | The buyer verified the original request, both attachments and the reference product. Count it only if the first attempt was unaided. |
| `review-difference` | A valid product differed from the example. Compare identifiers, semantics, postal code, serial number and files. Hold credit until independent review. |
| `buyer-rejected` | Record a failed delivery. Preserve the refusal and investigate the cause after scoring. |
| No receipt | Resolve the input, environment or verifier error. Recheck the retained file before scoring it. |

The scorer uses an isolated Python interpreter. It keeps three digests and the
outcome. Exit code zero denotes a reference match. Both a rejected delivery and
a difference require attention and return a nonzero code. The receipt contains
no evidence about assistance, who performed the task or the time taken.
Preserve the order and delivery separately. Check their hashes if a receipt is
transferred. A timestamp can change the outer ZIP digest between deliveries.

The original request requires a serial number to be present. A different
serial can therefore pass generic inspection. Check the exact synthetic
product, including asset `https://example.com/assets/pump-402`, serial
`SN-00402`, postal code `52062`, company logo and test marking. If release
changes affect the reference bytes, the buyer must review the differences
before updating the reference or using a new scoring baseline.

## Separate accessibility sessions

After the first-use attempts, test each row in English and German with
keyboard alone, an actual screen reader and actual browser zoom. Record the
browser, platform, reader and version, zoom level and any loss of focus or
information. Test 200% and 400% zoom on a 1280-pixel-wide desktop where
available. Avoid using browser developer tools to simulate the human test.

| Role | Task and observable outcome |
| --- | --- |
| Buyer | Issue an AAS 3.1 JSON AASX request named P-402 buyer trial, version 1.0, using IDTA 02006 v4.0, a required serial and independent BaSyx read-back. Keep the original file. |
| Supplier | Find and correct the postal error. Check that release is blocked before correction, apply the request and verify both attachments. Confirm the active focus after dialogs and an account lock. |
| Inspector | Compare the delivery with the separately held request. Read the result and save it. A different valid order must fail. Confirm the reason is announced and actionable. |
| Recovery | Back up a corrected synthetic draft. In another fresh profile, restore it, export and compare again. Never clear a participant's ordinary browser storage. |

Review after ten first-use observations. The proposed threshold is at least
eight unaided valid handoffs. Report the two languages individually too.
Keep the decision open while an inaccessible critical path, missing
accessibility review, unresolved difference or unverified recovery remains.
Obtain a named human review for the exact build. Save any remedial retest as
a separate dated observation.

## Independent study check

Keep the first-attempt ZIP for each delivery, including a rejected one. Give
the reviewer a dedicated directory containing only these files, named
`01.buyer.zip` to `10.buyer.zip` by slot. Exclude stopped attempts with no
delivery. Keep the saved `P402-study.json` outside that directory. Record its
SHA-256 and the approved local image ID independently. Require a separate
observation code per attempt, even if the exact same bytes were delivered.
For repeated ZIPs, review the underlying observations and enter the review
reference in the worksheet. Recheck that decision whenever an attempt changes.

From a trusted checkout on Linux or macOS with Python 3.11 or later, pass
the independent worksheet digest as `STUDY_PIN`, and the approved image ID
including its `sha256:` prefix as `IMAGE_ID`. Supply the interpreter from
the independently verified buyer kit. Do not select one supplied with the
study files. Use `--synthetic` for a rehearsal and keep it outside the
participant record.

```sh
python3 -I -S deploy/studio/qa/review_first_use.py \
  --study P402-study.json --study-sha256 "$STUDY_PIN" \
  --image "$IMAGE_ID" --deliveries results/zips \
  --buyer-python verifier/bin/python
```

The reviewer checks the recorded build, exact file set and every receipt
against a fresh buyer inspection of a bounded private copy. It compares
all ten slots, both languages, unresolved differences, accessibility
observations and blocking issues. It accepts both worksheet versions.
Version 1 has no field for the review of repeated deliveries. Reopen it in
the current worksheet to record that review and retain both versions.

| Result | Next step |
| --- | --- |
| Exit 2, refused | Resolve the evidence, configuration or verifier error. Do not charge a tool failure to a participant. |
| Exit 1, hold | Complete the missing or inconsistent observations and repeat the check. |
| Exit 1, stop | Investigate a blocking issue or a missed target. Preserve the first attempts. |
| Exit 0, review | Check the underlying records and obtain a human decision for this exact installation. |

The program checks file agreement and recorded answers. It cannot establish
who used the service, which build actually served them, consent, assistance,
equivalence of a different product or the quality of an accessibility session.
The study digest and the rehearsal flag alone do not authenticate a report.
Keep independent records for all of those decisions.
