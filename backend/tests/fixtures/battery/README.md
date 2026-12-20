# Loopline L48 battery handoff

The battery, buyer, files and values are fictional. The example tests
software interoperability. It carries no signature or certification.
All 146 leaf values, including the names of the four attachments, come
from `values.json`. The serial label, logo and pack drawing are static SVGs.
The single-page `handover.pdf` is a local rendering of `handover.html`.
Keeping the PDF here makes the bytes independent of the test host's fonts.

## Reproduce

Run from the repository root with the backend test dependencies.
Use a fresh directory for each run.

```sh
PYTHONPATH=backend python -m tests.studio_battery /tmp/loopline-example
PYTHONPATH=backend python -m pytest -q backend/tests/test_studio_battery.py
aas_test_engines check_file --format aasx /tmp/loopline-example/aas-3.0-json.aasx
```

The Python module exercises the issue, review and delivery endpoints,
opens the resulting ZIP, compares all four files and inspects against
a separately retained original. Each supported pair produces the buyer
request, AASX, buyer ZIP and inspection JSON. Compare product digests
across runs. The ZIP receipt and inspection timestamp record a new check.

| Target and AASX serialization | Expected result |
| --- | --- |
| 3.1 JSON | Uses `buyer.request.json` byte for byte. BaSyx agrees, with the two guide advisories described below. |
| 3.1 XML | Same field rules and reader checks. The external 3.0 checker rejects the 3.1 XML namespace. |
| 3.0 JSON | Same terms except for the target. CI also runs `aas-test-engines` on this package. The reader can report older IEC 61360 references. |
| 3.0 XML | The required BaSyx 2.1 read cannot be satisfied. The negative test keeps an existing order readable and blocks delivery. |

The ordered guide list and release hashes live in `buyer.request.json`.
The supplied 3.1 JSON and 3.0 JSON model bytes can coincide. A JSON model
does not declare an XML namespace, so inspection checks the target in the
original and delivery metadata separately. The tests verify each version,
matched rule and attachment hash on the reopened package. They also remove
each guide and each file, change the order or serial number and require
the original definitions.

## Definition choices

`definition-choices.json` lists two choices for this example and the SHA-256
of each selected compact definition. Part 1 supplies the manufacturer
identifier and Part 2 the document identifier. Part 4 contains different
definitions for the same IDs. The selection is explicit even if the
incoming definition order changes. The Part 5 StateOfCharge and Part 6
MaterialComposition definitions are excluded as documented in the
[guide notice](../../../app/services/studio/resources/NOTICE.md).
Requiring every original would make this request impossible.

The identifier system and field structures derive from the [Industrial
Digital Twin Association templates](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd)
by IDTA and contributors, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Studio uses its existing adapted plans. This fixture adds fictional
instance data and an independently stored buyer request.
