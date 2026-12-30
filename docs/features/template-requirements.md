# Template Requirements and Form Generation

When a template is selected, the editor generates its form from three sources
that IDTA publishes for every template release:

| Source | What the editor takes from it |
|---|---|
| **AASX package** | Structure of the submodel, value types, qualifiers, ConceptDescriptions |
| **JSON serialization** | Companion download that can differ in structure or example values from the package |
| **Specification PDF** | Notes, constraints written in prose, example values and the page where each element is specified |

The editor derives the form structure from the selected AASX. It also checks
the requested output profile and the supplied data. The PDF provides
guidance for the person filling in the form. Match the filename and digest
before reusing a review. For example, companion files in the same release
can differ in operation variables or omit example values.

## Which release is used

The upstream repository keeps templates as
`<status>/<Template>/<major>/<minor>[/<patch>]/…`, and a release folder can
contain newer patch folders next to its own files. The editor reads the whole
repository layout once and resolves, for every template:

- the **newest release** (for example `3.0.3`, not the `3.0` it patches),
- the template package of that release, preferring the template over filled
  samples and over the variant for AAS metamodel V3.1,
- the JSON and the specification PDF that belong to it. Patch releases often
  ship no PDF; the PDF of the same `major.minor` line is used then.

Keep the template number and release together when selecting a source.
For example, the pinned catalogue publishes both `02006@3.0.3` and
`02006@4.0`. Selecting by number alone does not distinguish the two lines.

Multi-part templates such as *Digital Battery Passport* are listed with one
entry per part. Their names join template and part with `~`, for example
`Digital Battery Passport~7_Circularity`.

A specific release can be requested with `version=3.0.2` (or `3/0/2`). A single
number (`version=3`) selects the newest release of that major line.

The *Configure Instance* step shows the release in use, the template file and
a link to the specification PDF, and warns when a newer release exists.

## Requirements read from the template package

### Qualifiers

Published templates spell qualifier types inconsistently (`SMT/Cardinality`,
`Cardinality`, `Multiplicity`, `SMT/SMT/Cardinality`, `SMT/AllowedValue1`).
Types are matched by family.

| Qualifier | Effect in the form | Validation |
|---|---|---|
| `SMT/Cardinality`, `Cardinality`, `Multiplicity` | Required marker, list and repetition counts | Error for a missing value or a count outside its bounds |
| `SMT/AllowedValue` (enumeration such as `pass;fail`) | Dropdown | Error when the value is not listed |
| `SMT/AllowedValue` (regular expression) | Pattern shown as constraint | Error when the value does not match |
| `SMT/AllowedRange` | `min`/`max` on the input | Error when out of range. An integer or an `xs:decimal` value is compared with the limits digit for digit, any other value as a double. See [Exact numbers](#exact-numbers) |
| `SMT/RequiredLang` | Required languages listed first | Error when a required translation is missing |
| `SMT/EitherOr` | Group of alternatives with active entries marked | Provide exactly one alternative within each submitted group of siblings |
| `SMT/ExampleValue`, `ExampleValue` | Placeholder and example line | Warning while the example is still in the field |
| `SMT/DefaultValue`, `SMT/InitialValue` | Shown as constraint | — |
| `SMT/AccessMode` (read only) | Read-only input | — |
| `FormChoices`, `enumeration` | Suggestions (free text stays possible) | Warning when the value is not listed |
| `FormInfo`, `Note`, `Comment`, `Constraint` | Shown as notes | — |
| `unit` | Unit next to the label | — |

Two published spellings also occur outside the four common values in
[the writing guide, table 9](https://industrialdigitaltwin.org/wp-content/uploads/2025/06/IDTA_How-to-write-a-SMT-v1.1.pdf#page=38).
Classic normalizes the form bounds and keeps the qualifiers in the output.

- [Capability Description, page 28](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Capability%20Description/1/0/3/IDTA%2002020_Submodel_Capability_Description.pdf#page=28)
  uses `TwoToMany` for `CapabilityComposedOf`. Each populated composition
  needs at least two links, each with a first and second endpoint.
- Provision of 3D Models uses `Three` on the item in an optional orientation
  list in [table 83](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%203D%20Models/1/0/IDTA_02026-1-0_Submodel_ProvisionOf3DModels.pdf#page=86)
  and [table 96](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%203D%20Models/1/0/IDTA_02026-1-0_Submodel_ProvisionOf3DModels.pdf#page=98).
  Supply three rows of X, Y and Z values or explicitly clear the optional
  list. A count check alone cannot establish that the vectors describe
  the correct coordinate system.

For an optional list with one prototype, distinguish the container's
cardinality from the minimum row count. When the prototype explicitly
requires rows, clearing the list removes the container from a new
instance. A zero minimum or a missing declaration keeps an empty list.
An omitted field retains its existing values. Check links to the list
and to its members before clearing it.

The [IDTA guide to writing templates, page 39](https://industrialdigitaltwin.org/wp-content/uploads/2025/06/IDTA_How-to-write-a-SMT-v1.1.pdf#page=39)
defines the choice within a group of siblings. A lone qualifier has no
competing sibling. Check each list row separately. Zero and false are
answers. Empty controls in other alternatives do not require child values.
When creating an instance, Classic removes unused placeholders only after
checking edits and incoming model references. Rewriting the template keeps
its alternatives.

### ConceptDescriptions (IEC 61360)

| Attribute | Effect |
|---|---|
| Preferred name | Field label when it differs from the idShort |
| Definition | Shown as the description of the field; the element's own description (which carries the specification notes in IDTA templates) is shown as notes |
| Value list | Suggestions with their value IDs; warning when the value is not listed |
| Value format (`X..10`, `NR1..7`) | Shown as constraint; warning when a text is longer than allowed |
| Unit | Unit next to the label |

### Value types

XSD value types select the input control (date picker, number input,
checkbox) and are checked on validation, including the bounds of the integer
types and the lexical form of `xs:duration` and `xs:gYearMonth`.

### Exact numbers

Numbers keep every digit between the package, the form and the export.

A browser reads a JSON number as a double, which holds every integer only up
to 2^53 (9007199254740992). The next integer, 9007199254740993, would come
back as 9007199254740992, and so would any `xs:long` or `xs:unsignedLong`
value near its limit. The editor therefore does this:

- **Values.** The UI schema sends an integer beyond ±9007199254740991 as its
  digits in a string (`"value": "9007199254740993"`). Smaller integers and
  `xs:double` values stay JSON numbers. `xs:decimal` values are strings, as
  before. The same holds for the `min` and `max` of a Range.
- **Form data.** The form sends a number when a double holds the typed text
  exactly and the typed digits as a string otherwise. The server accepts
  both for every numeric type.
- **Allowed ranges.** `allowedRange.min` and `allowedRange.max` in the UI
  schema are strings of plain decimal digits, for example
  `{"min": "0", "max": "18446744073709551615"}` or `{"min": "0.5", "max": null}`.
  They were JSON numbers before. A range written in hexadecimal or with an
  exponent is sent in plain digits. A limit that cannot be read as described
  under long input below (`inf`, `1e401`) is left out and bounds nothing,
  whatever the value type; when neither limit can be read, the range is
  shown as a note.
- **Integer types.** Every integer type is checked as a whole number and
  against its limits, including `xs:long`
  (−9223372036854775808 to 9223372036854775807) and `xs:unsignedLong`
  (0 to 18446744073709551615). `constraints` in the UI schema still carries
  the limits of the smaller types as numbers and none for the 64-bit types.
- **Ranges.** The order of `min` and `max` is compared digit for digit for
  an integer type and for `xs:decimal`, and as doubles for any other type,
  as before. A Range may leave one end blank.
- **Blank values.** A numeric value of spaces only is a blank, in validation
  and in the export.
- **Long input.** An integer or `xs:decimal` value is read only when it is
  written in the digits 0 to 9 and in at most 4302 characters, has at most
  4300 digits before the decimal point, zeros in front not counted, and at
  most 4300 places after it, and has an exponent of at most 400 either way,
  written in at most six digits. An integer sent as a JSON number is held to
  the same 4300 digits.
  `1e2000000`, `1e401` and `1e0000001` are refused instead of being
  expanded, and so are `1_000` and digits of other scripts. A sign counts
  towards the 4302 characters, so `-0.` followed by 4300 places is refused.
  Such a value is reported as not matching the type. The limits of an `SMT/AllowedRange` are read the same
  way, also when they are written in hexadecimal and also when the value
  type is `xs:double`, `xs:float` or not a number type. A limit that cannot
  be read this way is left out and bounds nothing: `inf`, `1_000`, `1e401`,
  `1e-401`, `1e0000001`, a limit of 4301 digits. Earlier versions read such
  a limit through a float, as infinity or as zero where it was too large or
  too small, and held values to that. That includes a negative limit
  with exactly 4300 places that is written without its zero or with an
  exponent, such as `-.` followed by 4300 digits: written out in plain
  digits it would be one character too long. A qualifier of more than 8664
  characters is not read at all and bounds nothing. Where Python runs with a
  lower limit for integer digits (`PYTHONINTMAXSTRDIGITS`), the server uses
  that lower limit.
- **`xs:double` and `xs:float`.** These values have no digit limit. A double
  rounds the text, to `INF` or to zero where it must, as before. The value
  is held to an allowed range as that double, and so is each limit, as
  before: `0.30000000000000001` is the double 0.3 and lies within a range
  that ends at 0.3. A limit beyond every double, from `1e309` to `1e400`, is
  infinity for these values: as a maximum it bounds nothing, and as a
  minimum it refuses every finite value. A limit written in hexadecimal is
  rounded to a double like one written in decimal, so a maximum of
  `0x20000000000003` (2^53 + 3) admits 2^53 + 4; earlier versions compared
  a hexadecimal limit as the integer it is. Only an integer type or
  `xs:decimal` is compared with its limits digit for digit. A value of any
  other type that has an allowed range is compared as a double too.
- **`xs:decimal`.** `NaN` and `Infinity` are not decimals and are refused.
  `xs:double` and `xs:float` still accept `INF`, `-INF` and `NaN`.

The browser gives early feedback on the limits of the value type and of
`SMT/AllowedRange`, for a Property and for each end of a Range. It does not
check the order of the two ends of a Range. The server checks every value
again when it validates and when it exports.

### Lists

The cardinality of a SubmodelElementList states how often the list itself
occurs, not how many items it holds. A list declared `[0..1]` therefore
accepts any number of items unless its item declares a bound.

## Format standards recognised in the specification text

Many requirements are stated only in prose, in the description of an element
and in the notes of the PDF: *"Country codes defined accord. to DIN EN ISO
3166-1 alpha-2 codes"*. The editor recognises these statements and attaches a
format hint to the field.

| Recognised from | Hint |
|---|---|
| "ISO 3166", "country code" | ISO 3166-1 alpha-2 (or alpha-3) country code, with the country list as suggestions |
| "ISO 639", "language code" | ISO 639 language code |
| "ISO 4217", "three-letter ISO currency code" | ISO 4217 currency code |
| "ISO 8601", "YYYY-MM-DD", "P[n]Y[n]M…" | ISO 8601 date, date-time, duration or time zone |
| "IEC 61406", "DIN SPEC 91406" | Identification link (http/https URL) |
| "RFC 2046", "MIME type" | Media type |
| Value type `xs:anyURI`, names such as `…Uri`, `…Url` | URI / URL |
| Names such as `EmailAddress`, `TelephoneNumber`, `GTIN`, `YearOf…`, `…UUID` | E-mail, phone number, GTIN (with check digit), year, UUID |

Every standard a text refers to (ISO, IEC, DIN, EN, RFC, VDI …) is also shown
as a chip next to the field.

Format hints are **advisory**: a value that does not follow the recognised
format produces a warning, never a blocking error, because the wording of a
specification is not a formal constraint.

Enumerations written as `IRDI (label), IRDI (label)` in a description — the
way IDTA specifications list ECLASS value lists — are offered as suggestions,
and the label of the selected identifier is shown below the input.

## Requirements read from the specification PDF

IDTA specifications describe every element in tables with the columns
*idShort*, *semanticId / description*, *value type / example* and
*cardinality*. The editor extracts these rows and matches them to the
elements of the form. For each matched field it adds:

- the notes of the specification, where the package carries none,
- an example value, where the package carries none,
- a link that opens the PDF on the page of the element,
- a remark when the cardinality printed in the PDF differs from the one
  declared in the package.

Extraction runs in the background the first time a release is opened (a few
seconds) and is cached. It is guidance only: validation is driven by the
package, and a missing or unreadable PDF simply yields no notes. Older,
Word-generated specifications are read less completely than the current
AsciiDoc-generated ones.

## Example values

Values in a template (`"Muster AG"`, `DE`, `2022-01-01`) illustrate the
expected format; they are not data about the user's product. The editor
therefore:

- marks every field that still holds the template's example,
- shows how many fields are affected and offers **Clear example values**,
- reports unchanged examples as warnings on validation,
- starts new list items empty instead of copying the examples of the first
  item.

Files uploaded for editing (kind *Instance*) are not treated this way.

## Offline and air-gapped installations

Set `TEMPLATE_REPO_DIR` to a checkout of
[admin-shell-io/submodel-templates](https://github.com/admin-shell-io/submodel-templates)
to serve templates, JSON and PDFs from disk without contacting GitHub:

```bash
git clone --depth 1 https://github.com/admin-shell-io/submodel-templates.git /srv/submodel-templates
TEMPLATE_REPO_DIR=/srv/submodel-templates uvicorn app.main:app
```

With Docker Compose the checkout has to be mounted into the backend
container and the setting has to name the path inside the container. Add a
`docker-compose.override.yaml` next to `docker-compose.yaml`:

```yaml
services:
  backend:
    environment:
      - TEMPLATE_REPO_DIR=/srv/submodel-templates
    volumes:
      - /path/on/host/submodel-templates:/srv/submodel-templates:ro
```

A directory without a `published` or `deprecated` folder is ignored with a
warning in the log, and templates are loaded from GitHub instead.

Without a mirror the repository layout is read with a single GitHub API
request and files are downloaded from `raw.githubusercontent.com`, which does
not count against the API rate limit. The layout is saved to disk and reused
when GitHub cannot be reached.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/templates` | Templates and template parts with `latest_version`, `versions`, `group`, `part`, `has_specification` |
| `GET /api/templates/{name}/versions` | Releases of a template, newest first |
| `GET /api/templates/{name}/documents/{specification\|json\|aasx}` | Download a document of a release |
| `GET /api/editor/templates/{name}/schema` | UI schema with requirements per element and the resolved release in `template` |
| `GET /api/editor/templates/{name}/specification-notes` | Requirements read from the PDF, keyed by idShort path |

## Known limits

- Elements other than lists that a template allows several times
  (`[0..*]` / `[1..*]` on a collection or property) are rendered once. Adding
  further occurrences in the form is not supported yet.
- Packages that contain several submodels are edited one submodel at a time;
  the submodel referenced by the shell is used.
- `SMT/AllowedIdShort` and `EditIdShort` are read and exposed in the schema
  but idShorts cannot be edited in the form.
