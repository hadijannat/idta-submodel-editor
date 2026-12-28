# Reconcile two sites and later routine operation

Use this optional, offline review with the [site qualification plan](08-dataspace-qualification.md#site-qualification-and-retest).
The site team keeps the approved plan, original register, signed receipts and
monitoring records in its restricted evidence store. Each export contains
opaque references. The only output to consider sharing is the aggregate report,
subject to the site's disclosure rules.

The tool compares four signed exports at each site. A passing calculation is a
request for human review. The calculation grants no deployment permission,
certification, technology readiness level or release approval. A site code and
four keys cannot establish that the participants are independent organisations.
Confirm the organisations, signatories, source records and deployment yourself.

## Learn with the synthetic example

Use Python 3.11 or later and OpenSSH with the
[sign and verify commands](https://man.openbsd.org/ssh-keygen).
Run from the repository root. The example creates temporary signing keys that
are discarded after use. It generates two illustrative pilots and two later
periods. All dates, companies, records and qualification references are fictional.

```sh
work=$(mktemp -d)
python deploy/studio/qa/site_example.py "$work/example"
python -m unittest discover -s deploy/studio/qa -p 'test_site*.py'
```

The example prints arguments for `site_review.py` relative to the example
directory. To run it in place, use the public example pins in the following
self-contained check. The real procedure obtains pins independently.

```sh
python - "$work/example" <<'PY'
import json
import subprocess
import sys
from pathlib import Path
folder = Path(sys.argv[1])
pins = json.loads((folder / "illustrative-pins.json").read_text())
cmd = [sys.executable, "deploy/studio/qa/site_review.py", "--synthetic",
       "--output", str(folder / "review.json")]
for phase in ("pilot", "routine"):
    for site in ("S01", "S02"):
        name = f"{phase}-{site}"
        cmd += ["--" + phase, str(folder / name), pins[name]]
subprocess.run(cmd, check=True)
cmd[cmd.index("--output") + 1] = str(folder / "plan-check.json")
subprocess.run([*cmd, "--plans-only"], check=True)
PY
```

Each example pilot has 200 distinct orders, 20 retries and one late receipt.
It also has 600 outage minutes plus 48 missing minutes in 129,600 scheduled
minutes. Both fractions are exactly 99.5%. A second late order or one further
unavailable minute would fail the relevant limit. The `--synthetic` flag only
accepts synthetic plans. Field mode refuses the examples.

## Agree before the observation starts

1. Confirm the right to process the underlying orders, the approved installation,
   monitoring schedule, buyer, receiver, deadline, operator, independent order
   register and support cover. Confirm the exact release and profile. Freeze
   test exclusions before recording results.
2. Agree on a `plan.json` for each site. Inspect a generated example for the exact
   structure. Use `siteWindow` 1, `evidenceClass` set to `field`, a site code
   such as `S01`, the phase and the four SHA-256 values for the release, profile,
   actual deployment and configuration. Store lowercase digest hex without a
   prefix. Obtain each plan's SHA-256 from the independent approval record.
   A digest provided by the person handing over the exports is insufficient.
3. Enrol a different Ed25519 public key for the register, supplier, buyer and
   operator. Store each as `ssh-ed25519` followed by one space and the public
   key body, without a comment. Validate owners, permitted use, expiry, rotation
   and revocation separately. Different sites need independent register, buyer
   and operator keys. A common supplier may serve both.
4. Use UTC times in `YYYY-MM-DDTHH:MM:SSZ` form. Start and end are whole
   minutes. Each interval includes its start and excludes its end. List the
   scheduled service intervals, pre-approved maintenance intervals, required
   drill identifiers, minimum volume and agreed receipt deadline in seconds.
   Intervals in each list are sorted, non-overlapping pairs. The clock starts
   when the approved system, independent receiver and monitors are all active.
5. Freeze a common reporting cutoff for all four exports at the end of the
   window plus one receipt deadline. This covers the latest possible order.
   If a low-volume period needs extending, retain the earlier evidence, approve
   a continuing window with the same start and controls, and reconcile all
   original orders again. Never remove a failed period after seeing the results.
   A material change requires a new affected observation.

For a pilot, `qualification` is null. For routine use, include the accepted
joint `decisionSha256`, its `qualifiedUTC` time and this site's
`pilotPlanSha256`. Both pilots must have reached their cutoffs before the
decision. Both subsequent periods must start on or after that decision.
The proposed additional period is six calendar months. An unavailable
day of month falls on the last day of the sixth month. Use at least 200 new
orders per site. Keep the release and profile fixed for this comparison.
A release board must decide how to requalify a changed version.

## Check the plans before collecting orders

Use `--plans-only` with the same site folders and independently retained plan
hashes. The command reads each `plan.json` and asks the local OpenSSH tools
to parse the enrolled public keys. It leaves the signed exports untouched.
A site can run it before creating any exports.

```sh
python deploy/studio/qa/site_review.py --plans-only \
  --pilot "$SITE_A_PILOT" "$PIN_A" \
  --pilot "$SITE_B_PILOT" "$PIN_B" \
  --output "$work/plan-comparison.json"
```

For a single pilot, omit the second `--pilot`. A `second-pilot` hold
identifies the missing second site. It does not prevent preparation at the
first site. After qualification, supply both pilot plans and both
`--routine` plans to check their references, dates and common decision.
Use `--synthetic` only with the example plans. The `--monthly` option needs
observed exports and cannot be combined with `--plans-only`.

Check `earliestEndUTC`, `cutoffUTC`, `scheduledMinutes` and the number of
drills for each site. Only scheduled minutes covered by maintenance are
excluded. The two budgets apply to the proposed 99.5% thresholds. For
200 orders, at most one can miss the receipt deadline. For 129,600 service
minutes, at most 648 can be unavailable or missing. The final review
recalculates the rates from the actual order count and recorded minutes.
A budget never permits a false acceptance or unapproved data loss.

The report uses `sitePlanCheck` and sets `observationsChecked` to false.
Exit 0 means the plans are consistent enough for review. Exit 1 reports a
hold such as a short window, no scheduled service time or a reused signer.
Exit 2 rejects invalid input or an existing output path. Keep the report
private and verify the key owners and deployment independently. A plan
check grants no site approval or readiness level. Run the signed review
without `--plans-only` after the receipt cutoff.

## Prepare and sign four exports

For a managed file exchange, [check the signed receipt for each accepted
order](14-file-receipts.md) and retain the original buyer decision and operator
read-back. After signing the exports, use the per-order audit with the
approved window digest to verify their links. For an all-file window, use the
[complete acceptance audit](14-file-receipts.md#audit-an-entire-file-window)
to check every approved order, both signatures and the first receipt register
against the four signed exports before comparing the sites.


Each UTF-8 JSON file contains exactly `role`, `planSha256`, `cutoffUTC`
and `records`. Submit a single row per eligible order per ledger. Use an
opaque 32-byte random order key encoded in lowercase hex, stable across
retries, all parties and future observations. Keep the private mapping to
source orders separately. Public order numbers, identity tokens, raw
payloads, personal data and commercial dictionary contents stay out.

| File | Responsible party and contents of records |
|---|---|
| `register.json` | Independent registrar lists every eligible order, including failed starts. Retain the order key, original request SHA-256 and original UTC start. Exclude synthetic tests and retries. |
| `supplier.json` | Delivery operator links the same order and original to the attempt count and unique audit record hash. A transfer has a delivery time and product SHA-256. A failed or pending order has nulls for both. |
| `buyer.json` | Independent buyer links the order key, original and product hashes to a signed receipt or rejection, its decision and verification time. Each receipt hash must be unique. Check the original signature, authority, product bytes, attachments, semantic values and permitted differences separately. |
| `operator.json` | Monitoring owner supplies healthy and outage intervals, all four incident counts, whether a material change occurred, exercise records and every scheduled restore. Use the exact field names shown in the example. An unperformed exercise is null. A restore lists a clean result, measured loss and recovery times in seconds, and a reference hash. |

Use a distinct supplier audit record for each order across all sites and
periods. If a batch shares one ledger file, retain the original file and
identify the individual records separately. Reusing an audit reference in
one window puts it on hold. Reusing one across windows puts the joint review
on hold, even when both individual reports would otherwise pass. Investigate
the underlying records and keep the original exports.

Each party signs its own completed export. For example, the buyer signs the
exact bytes in the following command and provides `buyer.json.sig` with
`buyer.json`. Keep private keys outside all evidence folders.

```sh
ssh-keygen -Y sign -f "$BUYER_SIGNING_KEY" -n idta-smt-site-window-v1 buyer.json
```

Retain the plan and all eight export and signature files at each site. The
parser accepts integer numbers and unique fields. It limits each plan to
2 MiB, each export to 32 MiB, signatures to 8 KiB and one interval to three
years. Agree any larger export process and test it before the period starts.

## Look for gaps in actual use

Add `--monthly` to a review command below to include counts for every UTC
calendar month touched by each site window. The optional report can reveal
quiet periods and small order volumes. Restrict its distribution. The
default report leaves out the monthly breakdown.

Compare `eligible`, `onTime` and `daysWithOrders` with the original register
and the agreed operating schedule. The start of the order determines its
month, even if its deadline passes in the next month. Partial months use
only the minutes inside the observation window. For scheduled service,
pre-agreed maintenance is excluded. Outage takes priority over a successful
probe in the same minute.

A month with no new orders still appears. The six-month synthetic example
deliberately illustrates why this matters. It meets the aggregate volume
target even though its orders fall in the first three months. Ask the site
owner to explain quiet periods and confirm representative use against source
records. The optional breakdown adds no monthly pass threshold and awards no
readiness level.

## Reconcile separately, then jointly

```sh
python deploy/studio/qa/site_review.py \
  --pilot "$SITE_A_PILOT" "$PIN_A" --pilot "$SITE_B_PILOT" "$PIN_B" \
  --output "$work/pilot-comparison.json"
python deploy/studio/qa/site_review.py \
  --pilot "$SITE_A_PILOT" "$PIN_A" --pilot "$SITE_B_PILOT" "$PIN_B" \
  --routine "$SITE_A_ROUTINE" "$NEXT_PIN_A" \
  --routine "$SITE_B_ROUTINE" "$NEXT_PIN_B" \
  --output "$work/routine-comparison.json"
```

The two-site calculation never pools rates. One site alone yields a hold.
Availability uses scheduled minutes after the pre-agreed exclusions. Outages
override healthy readings. Every remaining minute without a probe counts once
as unavailable. For each eligible order, only an independent acceptance at or
before the original deadline counts as timely. A retry never resets the clock.
A rejection remains in the denominator. A missing receipt on a completed
transfer also holds review. Every restore must be clean with no more than
900 seconds of lost state and no more than 14,400 seconds to recover.

| Outcome | Response |
|---|---|
| `review` · exit 0 | Examine the source records, signatures, independent participants, deployment and restore evidence. Obtain site, buyer, security and release decisions. No automatic award follows. |
| `hold` · exit 1 | Resolve missing evidence, low volume, performance, material changes or recovery gaps. Preserve the earlier report. |
| `stop` · exit 1 | Suspend the affected route. Investigate unauthorised activity, a wrong approval, loss, duplicates, binding errors or failed access controls. Obtain authority before resuming. |
| Invalid evidence · exit 2 | No usable result. Check the external pins, signatures, UTC sequence and fresh output location. Preserve the original records and investigate integrity problems. |

The checker verifies independently signed extracts. It cannot prove the
completeness of a source system or the truth of a countersigned assertion.
Inspect records for unreported work, alternate identifiers, backdating, lost
attempts or unapproved exclusions. Verify the underlying receipt signatures,
individual incidents, drills and on-call arrangements. Recheck the
[dictionary gates](10-dictionary-qualification.md) and the actual partner
exchange where the declared profile includes them.
