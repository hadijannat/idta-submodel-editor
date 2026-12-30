# Supplier Studio

Open [Supplier Studio](http://localhost:8080/studio) with the editor services running. The original template editor remains at [the root of the site](http://localhost:8080/). The standalone Mac app includes the same workspace and its own local checker.

![Pump P-402 with an unconfirmed postal code and the corresponding supplier row](supplier-studio-workspace.png)

Use HTTPS when hosting the browser workspace outside localhost or a loopback address. The browser needs a secure context to generate product identifiers and verify downloaded bytes.

## Choose a starting point

| What you have | Where to start | What happens next |
| --- | --- | --- |
| A purchase specification | **Design requirements** | Select releases, define rules and download a request for the supplier. |
| My original order and a delivery | **Inspect delivery** | Compare the delivered product with my version of the requirements. |
| An AASX, JSON, XML or buyer ZIP | **Check a file** | Inspect the contents before creating or replacing a draft. |
| A CSV or Excel export | **Import a catalogue** | Map the columns and preview each row before saving. |
| A request from a customer | **Respond to a request** | Load the request or choose delivery rules. |
| A template number or name | **Start with a template** | Pick a quick start by version or use **Browse all guides** to search the installed choices. |

![Supplier Studio showing the pump example, file and spreadsheet import, buyer request and five versioned quick starts](supplier-studio-start.png)

When you already have drafts, choose **New product** to reach the same guides. Use **IDTA catalogue** for published sources, older versions and file comparisons.

## Prioritize your product list

**Needs input** shows drafts with known issues. **Review pending** means a guide still has to load before Studio can check its fields. **Ready to check** means the quick checks found no issues. Run **Review package** to check the actual export.

The editor and list flag identifier collisions, spaces around an ID, template instances and missing or duplicate shell links. When the IDs are correct, use **Relink shell to these submodels** to rebuild the shell links. For a Digital Nameplate, Studio also checks local file paths, missing attachments and conflicting media types. It leaves an absent media type empty.

When you duplicate a product, Studio gives each submodel a new ID and updates links with a unique target. If two original submodels share an ID, Studio leaves their links unresolved. Check each affected reference before delivery. Relinking the shell only repairs the shell's list of submodels.

The server checks the complete model, the reserved IDs in the installed templates, all package parts and the buyer requirements. Local feedback covers common edits and cannot establish that the exported archive is valid.

Search within a status by product or model name, manufacturer, buyer, identifier or template. For example, enter `Centrifugal pump` to find both example products or paste a product link to narrow the list. Studio checks names in every language on the nameplate. **Hide examples** keeps fictional products out of view. **Check catalogue** lists only matching products. It still checks for identifier conflicts with products outside the selection. Clear the filters to see the whole list again.

## Try a complete delivery

1. Select **Open example**. Pump P-402 has a missing postal code. **View source row** shows the fictional supplier record that contains it.
2. Select **Use 52062**. Check **Files** for the example logo and test marking. **Identifiers** shows which shell, asset and submodel the file will describe.
3. Choose **Review package**. Check the target model and format, inspect the buyer rules and look at the results for the reopened file.
4. Choose **Buyer ZIP** to package the checked product with its review. **Download AASX** saves just the product. **Print report** produces a human-readable review with the file hashes.
5. On another device, use **Open file** on the buyer ZIP. Inspect the results and decide whether to apply the enclosed buyer request. A second draft of the same product in the same catalogue can legitimately trigger an identifier collision.

Example products and test marks are fictional. Start from **New product** for real equipment.

![Package review with model, buyer, file and independent reader results](supplier-studio-review.png)

## Design buyer requirements

Choose **Design requirements** on **Products**. You can start with a blank order, choose a saved request under **Start from**, or use **Import JSON**. Importing a v1 request creates a separate v2 copy with the original package conditions. The schema version describes the file format. Your revision identifies an agreement with a supplier.

1. **Guides**. Enter a name such as `P-402 · Process pumps` and revision `1.0`. Search for `02006` and choose **Digital Nameplate v4.0**. Each selected guide requires a matching submodel, even if you add no field rules.
2. **Field rules**. Search for `TypeNameOfProduct`. Confirm the full path, choose **Add rule** and set **Condition** to **Text in each language**. Enter `en`, choose **Add language** and enter `de`. Keep **Required** and **Every occurrence**. Add a supplier note if the source of the name matters.
3. **Delivery**. Select AAS 3.1 and AASX with JSON. Choose **Independent BaSyx read-back** if your receiver needs it. File attachments require AASX.
4. **Review and share**. Check the guide version, field rules, delivery conditions and fingerprint. Choose **Save locally** to retain the revision in this browser. Choose **Download request** to share the JSON file. Keep your original with the order. The supplier can now [fulfil the checklist](#fulfil-a-versioned-field-checklist). Use **Start product** to try the request yourself.

![Buyer Requirements Designer with a rule for the English and German product name on a digital nameplate](buyer-designer.png)

**Changing an agreement**. Choose **New revision** after review, or change the revision on an imported copy. Compare the old and new terms before sharing. A saved name and revision cannot be reused for different rules. Download alone does not save to the local catalogue. Studio remembers downloads while the Designer is open. Retain the file to compare revisions across devices or sessions.

**Protecting your work**. A browser cannot confirm that a download reached disk. Check the file before closing. Studio keeps the unsaved warning until you save locally or explicitly discard. The macOS app also clears the warning after a successful file write. If the local revision check is unavailable, choose **Save recovery copy**. Keep the private `.request-draft` file and reopen it in the Designer with **Import JSON** after storage is restored. Review the terms and download a checked request before sending it to the supplier.

**Choosing a condition**. Search by label, full path, unit or concept ID. Studio offers only conditions supported by that position. Check a value is present, match one exact value, select from a list, set an inclusive range, require translations, allow specific media types or require an HTTPS link. Link checks do not visit the address. Preserve leading zeros and spaces when an exact code matters. A recommendation may remain open. It cannot remove a required template field.

**Coverage**. The [bundled snapshot](../reference/studio-guides.md) offers 77 choices across 75 published release lines. Of 8,095 field positions, 8,094 support rules. In `02021@1.0.3`, `TransformationMechanism.RackDrive.MovingPart` has conflicting published types. Studio shows the position and disables rule creation. Requests can have up to 256 field rules and must fit within 64 KiB. Checking the order verifies its structure and known guide constraints. Review a real product separately to determine whether it satisfies the order.

**Checking a product link**. If the buyer requires an HTTPS link for the Digital Nameplate v4.0 product identifier, the editor and product list flag common problems as you type or save. For example, use `HTTPS://example.org/a%20b` for a path containing a space. Studio preserves the spelling you enter and never visits the link. Ordinary external file references can still use HTTP.

**Ready to check** means the local checks found no immediate issue. The browser uses its own URL parser and can flag unusual hosts, such as a malformed numeric IP address. **Review package** applies the full model and buyer rules to the export, including recommendations, repeated submodels and other fields. Incoming inspection checks the received file against the selected request independently.

## Try a bilingual buyer request

A pump buyer needs the product name in English and German. The attached
logo and test marking must travel with the product. The receiver asks for
Digital Nameplate 4.0 in an AAS 3.1 package with JSON inside.

1. Save the [sample buyer request](pump-buyer.request.json) as a JSON file.
   In the example pump P-402, confirm **Use 52062** if the postal code is
   still missing.
2. Open **Buyer requirements** and choose **Load JSON**. Check the request
   name **Example pump buyer** and version **1.0**. Choose **Apply request**.
3. Select **Review package**. The English name is present. Select **Fix** on
   the missing translation and enter `Kreiselpumpe` in **Product name · DE**.
4. Review the package again. Confirm the independent reader passed and both
   attachments are present. Choose **Save report** if you need an internal
   record, then **Buyer ZIP**. The download returns you to the product.
5. In a fresh browser profile, use **Check a file** to open the ZIP. Look for
   **Buyer ZIP matched**. Check **Apply the enclosed request** if you agree
   with the rules, then select **Open as new draft** and run the review again.

The ZIP contains `product.aasx`, `checks.json`, `Review.txt` and
`buyer.request.json`. Compare the SHA-256 of the product with the one in
the report. The ZIP itself has a different digest. The receipt is unsigned.
Confirm the sender separately and test the file in the intended receiving system.

For a real order, start with **Respond to a request** from an empty
workspace, load the buyer’s own JSON file and select **Choose product**.
Use the customer’s terminology and translations.

### Fulfil a versioned field checklist

Use the [pump procurement request](pump-v2.request.json) with **Pump P-402** to try field-level checks. Schema v2 describes the file format. Version **2.1** identifies this particular order.

1. Choose **Use 52062** on the pump, then **Buyer requirements** → **Load JSON**. Check the buyer, order version, guide release, package terms and field list before applying it.
2. Select **Review package** → **Unmet only**. The German name is required and the French manufacturer name is recommended. Choose **Go to field** for `TypeNameOfProduct` and enter `Kreiselpumpe` in **Product name · DE**.
3. Review again. The package is ready with a warning. A recommendation can remain open. The attached logo and the HTTPS link must still pass their own checks. Select **Go to field** on the French recommendation to add it if available.
4. Save the **Buyer ZIP**. Keep the buyer request and product hashes with the order. Reopening the ZIP checks both files against the included receipt. For an independent decision, apply the request you originally issued and run a fresh review.

![The reviewed pump meets four of five rules. The optional French name remains open.](buyer-checklist.png)

Each guide is required, including a guide with no added field rules. With **Every occurrence**, each relevant row in each matching submodel needs a value. With **At least one per submodel**, one matching row in each submodel suffices. **Add guide** selects the requested release when available. Resolve an incompatible existing template before trying to add a substitute. Guide checks and package rules still apply if a field is only recommended.

**Recheck repeated fields from Classic.** A second contact can be named `ContactInformation__01__`. Within either contact, a second language can be named `Language__01__`. With two languages per contact, the `ContactInformation.Language` rule must check four values. A single mismatch must block an **Every occurrence** rule when it is required. The same three matching values satisfy **At least one per submodel** in this example.

Use a new request version when instructions change. A saved name and version cannot be overwritten with different rules. **Save request** downloads a portable copy. A v2 request is read-only in the supplier checklist. Send a correction back to the buyer before changing the agreed terms. When the request requires BaSyx read-back for AAS 3.0, use AASX with JSON. BaSyx Python 2.1 cannot read the AAS 3.0 XML namespace. The designer checks the package choice with the server before issuing a new request. An existing order with this combination can still be opened and inspected. Delivery remains blocked if its required reader cannot verify the package.

## Find the right IDTA release

[Browse the published releases](../reference/studio-guides.md) for a direct link to each specification, its source files and the results for that version.

Choose **IDTA catalogue** on **Products**, or **Browse all IDTA templates** while creating a product or adding a submodel. The draft label, asset kind and buyer request stay in the form. Search by number, English or German guide name, top-level field, semantic ID, file name or SHA-256. For example, try `02034 MaterialNumber`, `02066 APWT` or `IDTA 02004 v2.0.3`. **Save CSV** exports only the visible results.

**Fields for buyer requests.** Open a guided release to see how many positions that exact release has, how many of them a buyer request can require, which checks a request can ask for and how many positions accept each check. A position that cannot be required is listed with its path and the reason. Under **Coverage**, choose **Buyer fields with limits** to list the guided releases that have such a position. In the current snapshot that is `02021@1.0.3`. **Save CSV** adds the guide key, both totals, the checks and the unavailable paths in five columns at the end of each row. A row with two guides separates their values with ` | ` in the same order. The figures are built into Studio together with the guides, so opening a release asks the service for nothing more.

![Buyer request fields of a guided release in the IDTA catalogue](supplier-studio-field-support.png)

If you see **Buyer field figures unavailable**, Studio could not verify the figures for at least one guide. Open the release to check which guide is affected. Studio hides the figures for that guide and keeps any verified figures for the other guide visible. The limits filter includes the release. You can still open the guide and use the Buyer Requirements Designer.

The catalogue makes four separate statements. **Guided** means Studio has a form for the exact release. **Field support** counts the positions of that release, how many of them a buyer request can require and which checks it can ask for. **Conformance** is whether one product meets the template and a request. Studio checks it for each product and the service decides. **Acceptance by a receiver** is whether another system takes the package. Only that system can show it, and the catalogue does not test it.

Paste a release into **New product** or **IDTA catalogue**. For example, `02017@1.2.2` selects a patch. `02017 v1.2` finds the release line. In **Releases**, choose **Include older patches** to see earlier versions of that line. A three-part version such as `02004@2.0.3` finds its earlier patch directly. The status filter still applies.

You can also paste a specification’s PDF filename or printed ID. For example, `IDTA 02011-1-1` finds the general hierarchy guide and `IDTA-02011-1` finds the IEC 81346 extension. One document may cover several patches. Use `@` to request a specific template version.

**Compare IDTA website** searches the versions the website lists, which may omit the patch number.

The `02001@1.0.3` release contains two templates. When creating a product, choose **Module type package** or **Process equipment assembly**. The guide key `02001@1.0.3~pea` selects the assembly directly.

If you already have an AASX or JSON file, choose **Find by local file** under **Releases**. Studio checks the bytes on your device against all 235 releases, including older patches, deprecated templates and samples. It keeps your filters and CSV unchanged. Choose a match to see the exact release, then use **Back to results** to return. Different names and even different releases can share identical bytes, so confirm the intended version with your supplier. An edited or reserialized file can have different bytes.

If the catalogue cannot load, **Retry** requests the data again. **Guided templates** returns to the form with your entries intact. The five quick starts load at startup. Other guides load separately from the local service when selected.

![Choosing a guided release in the IDTA catalogue](supplier-studio-catalogue.png)

The bundled [repository snapshot](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd) has 75 published and 9 deprecated release lines. A line groups one template or part by major and minor version. The 75 published lines cover 70 template or part folders. A number can have multiple parts or releases. **All statuses** plus **Include older patches** lists 235 releases with 394 AASX and 344 JSON files. Choose a result to inspect versions, the specification if available, original files and individual check results.

| Choice | What it does |
| --- | --- |
| **Guided in Studio** | Offers 77 choices across all 75 published lines in this snapshot. Each line has a guide for its newest patch. The 02001 file contains two templates. Studio matches number, version, semantic ID and source digest. Choose Handover Documentation 2.0.4 or its earlier 2.0.3 patch explicitly in the version list. |
| **Opens in Studio** | At least one original, non-sample AASX or JSON opened in the inspection test. Download a listed original, then choose **Open file**. **Check a local file** compares bytes on this device without uploading the file. A digest match alone says nothing about model validity. |
| **Open in classic editor** | Opens the selected name, publication status and version in a separate browser tab. Your current product stays in Studio. The running service must provide that release. A missing or mismatched release identity stops the handoff. If the repository index is disabled, use the classic editor’s directory picker for manual selection. The standalone Mac app only includes Studio. |
| **Compare IDTA website** | Compares 118 [Content Hub](https://industrialdigitaltwin.org/en/content-hub/submodels) entries captured on 14 December 2026 against the snapshot by identifier and major/minor version. It shows 65 matches, 10 status differences, 2 alternate identifiers and 41 entries without an exact match. An entry in development can appear on the website before release files exist. |

The tests use synthetic values. On the newest patch of each published line, 74 of 75 opened an original, 49 passed the combined classic checks and 30 could be delivered and reopened through the separate buyer ZIP test starting from a classic export. These are **independent filters**. The intersection contains 27 published lines. Classic checks cover schema reading, template round trip, referenced files and media types, export, the uploaded `idShort`, strict BaSyx reading, instance checks and the AAS 3.1 model. A reader warning is shown separately. The buyer test requires an independent read and compares the reopened environment, file digest and buyer request. See the release details for blockers, including inherited identifiers, empty list entries, non-listed codes and mutually exclusive fields. As Studio learns more template rules it can detect more issues in unchanged classic samples. A guided product starts with fresh identifiers and receives its own review. The counts measure these specific examples and do not certify customer import or comprehensive template conformance.

The unassisted check gives no approval when a source has different concept
definitions under one ID. An operator must [select the agreed definition](../reference/api-endpoints.md#review-conflicting-concept-definitions)
in Classic. Some input templates give a submodel and a concept the same ID.
Assigning a fresh instance ID can preserve both objects for delivery. Rewriting
the original template with the collision still present fails the combined
test, even if a separate instance passes the buyer ZIP check. In
`02017@1.2.2`, the reader can retain 32 empty Property lists previously
omitted. Their missing value type requires a [separate decision](../reference/api-endpoints.md#review-an-empty-property-list-without-a-value-type)
before the editor makes them text lists.

### Where the IDTA lists differ

Use the [published release index](../reference/studio-guides.md) to agree on a version with your buyer. The guide count follows files in the IDTA repository. Of 73 entries marked Published in the [Content Hub](https://industrialdigitaltwin.org/en/content-hub/submodels) snapshot, 65 match published lines directly. The other eight need a closer look.

- **Two identifiers differ.** Search for `02011-1` in Studio or the documentation index to find the IEC 81346 extension. Its Git version is 02011 v1.0.3. The general hierarchy guide is 02011 v1.1.4. The Hub’s 02099 corresponds to 02099-1, Digital Product Passport metadata.
- **Five lines are deprecated in Git.** These are 02003 v1.2, 02006 v2.0, 02015 v1.0, 02016 v1.0 and 02023 v0.9. Select **All statuses** to inspect them.
- **One version lacks matching source files.** The Hub lists 02021 v1.1 but links to the [1.0 specification](https://industrialdigitaltwin.org/en/wp-content/uploads/sites/2/2024/01/IDTA-02021-1-0_Submodel_Sizing-of-Power-Drive-Trains.pdf) and the [1.0 directory](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Sizing%20of%20Power%20Drive%20Trains/1/0). Studio offers 1.0.3. Confirm that version before starting.

The **02008** guide uses the published time series data model. The [specification, section 2.6](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Time%20Series%20Data/1/1/3/IDTA%2002008-1-1_Submodel_TimeSeriesData.pdf#page=31), places operations in a non-normative outlook. The separate file with operations is available for inspection.

## Work through a guided release

**New product** offers five quick starts and **Show all guided templates**. Enter a template number or search in English or German. Studio shows the exact patch before creating the instance. Open **Field details** for the source description, data type, examples and semantic ID. Examples are hints only. New products start with fresh identifiers and no supplied measurements or media types.

| Work to do | Guided releases |
| --- | --- |
| Identify a product, exchange specifications or supply documents | 02006 Digital Nameplate, 02003 Technical Data, 02004 Handover Documentation |
| Share contact, software and connectivity details | 02002 Contact information, 02007 Software nameplate, 02022 Wireless communication |
| Describe equipment and operating conditions | 02013 Reliability, 02014 Functional safety, 02019 Plant asset management |
| Record a measurement or production run | 02029-1 Measurement value, 02031-1 Process parameters, 02031-2 Executed processes |
| Prepare manufacturing data | 02034 Materials, 02038-1 Plastics and rubber moulds, 02046 Workstation matching, 02066 Process variables |
| Supply engineering records | 02005 Simulation models 1.0 and 1.1, 02008 Time series, 02009 OPC UA server |
| Compare environmental data | 02023 Carbon footprint, 02080 Plastic waste material data |
| Document production and equipment | 02032 Steel inspection documents, 02047 Automated guided vehicles, 02097 Safety instrumented systems |
| Prepare a battery passport | 02035 parts 1–7, from nameplate to circularity |
| Represent a module, hierarchy or schematic | 02001 Module type package and process equipment assembly, 02011 Hierarchies 1.0 and 1.1, 02012 DEXPI, 02037-1 Automation engineering schematic |
| Map control functions and capabilities | 02015 Control component type, 02016 Control component instance, 02020 Capability description, 02027 Interface mappings 1.0 and 2.0, 02053 Control configuration |
| Locate, size or maintain equipment | 02010 Service request, 02018 Maintenance instructions, 02021 Power drive sizing, 02026 3D models, 02036 Product changes, 02045 Asset location, 02048 Predictive maintenance |
| Document a data lifecycle | 02056 Data retention, 02058 AI dataset, 02059 AI deployment, 02060 AI model nameplate |
| Configure connections | 02017 Asset interfaces 1.0, 1.1 and 1.2, 02062 Interface connectors |
| Exchange quality and procurement records | 02049 Machining quality control, 02050 Purchase order, 02063 Intelligent information for use, 02065-1 Digital quality documents, 02068 Company data |
| Plan a factory and production | 02067 Production calendar, 02075 Factory automation for plant planning, 02076 Energy flexibility |
| Record safety information | 02064 Safety instrumented function, 02079 Safety instrumented system device, 02096 Equipment under control, 02102 Fire protection on railway vehicles |
| Plan an end of life | 02078-1 Management, 02078-2 Material composition, 02078-3 Circularity |
| Identify a digital product passport | 02099-1 Digital product passport metadata |

Use the version selector for 02006 Digital Nameplate 3.0.3 or 4.0. A buyer asking for v4 still requires v4.

Try **02029-1** with a recorded reading. Select **Next missing field**, then enter its value, unit, quantity, timestamp and quality. Choose **Review package**. If the second reader changes the spelling of a number or timestamp, compare the formats with the recipient. For example, BaSyx can return `0` as `0.0` or `Z` as `+00:00`. Studio keeps the entered text. A buyer who requires the independent reader blocks delivery on such a difference.

- Search for a nested field by label or semantic ID. Long groups show 40 fields per page. Search and **Next missing field** can take you directly to another page. Required values in an optional group become active when you add it. **Add another** creates a separate entry. The [IDTA template authoring guidance, section 9.4](https://industrialdigitaltwin.org/wp-content/uploads/2025/06/IDTA_How-to-write-a-SMT-v1.1.pdf#page=42) describes numbered names. An anonymous list member stays anonymous.
- For a process parameter group without predefined members, add a property with a unique `idShort`, the agreed type and an optional semantic identifier. Use **All fields** to edit supported values in imported extensions. Studio preserves extensions and cannot validate the meaning agreed by trading partners.
- When two releases define the same concept ID differently, **Compare** shows both definitions. Tick each ID to keep the current product definitions, or cancel to keep your draft unchanged. **Technical details** → **Definitions** identifies these conflicts after adding the submodel. Studio cannot automatically restore a single original for a disputed ID.
- For an AAS reference, choose an external identifier or a model path and enter keys in order. A list index starts at zero. Studio does not visit the target. For a Blob, select a file, check its media type and choose **Use these bytes**. The bytes become part of the model. The file picker and a template hint do not establish its format. AAS 3.1 permits an unknown media type to stay empty.
- Integer properties and range endpoints need whole numbers, even when the template gives no additional limits. For example, `iolv_byteOffset` in 02017 accepts zero and larger integers. `AspectNumber` in 02011 v1.0 uses [`xs:unsignedShort`](https://www.w3.org/TR/xmlschema11-2/#unsignedShort) and accepts 0 through 65535. Correct the highlighted value before reviewing the package. Studio keeps the digits you enter. For fixed-width types such as `xs:unsignedShort`, Studio accepts up to 4,300 digits including leading zeros, excluding the sign. This is the default Python conversion limit. The datatype’s numeric range still applies.
- An optional code can be omitted. If a value is present, choose one of the listed codes. For example, 02019 accepts `low`, `medium`, `high` and `critical` for `FailureProbability`. Spaces and byte order marks are outside the list.
- In 02080, enter percentages from 0 to 100 inclusive. Studio checks all five published percentage intervals, including values inside repeated groups.
- When a group has mutually exclusive alternatives, remove the current choice before adding another. This rule applies within one parent, so separate rows can use different alternatives. **Field details** also shows declared data quality levels. Suppliers still need to agree with the buyer on which level applies.
- **Review package** checks the supported field structure and cardinalities, types, [list ordering](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/submodel-elements.html), declared semantic references and coded choices from the pinned template. An empty guide without mandatory values produces a warning. A completed progress bar covers required inputs only. Check business constraints, units, relationships between fields and PDF-specific conditions with the buyer. For example, 02031-2 defines `ProcessResult` as a string in JSON but an integer on page 13 of the PDF.
- The independent comparison treats [IEC 61360 value lists](https://industrialdigitaltwin.io/aas-specifications/IDTA-01003-a/v3.1.1/specification.html) as sets of complete value and reference pairs. It still detects missing or changed pairs, changed reference key order and different list item order.

### Link assets and describe capabilities

![A process equipment assembly links the cooling module to its factory acceptance test protocol](supplier-studio-links.png)

- **02001** includes two templates and four example instances in one [MTP release](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/MTP/1/0/IDTA%2002001-1-0_Submodel_MTP.pdf). Select **Module type package** or **Process equipment assembly** in the catalogue. When opening the exact published file, choose the template in the file. The new product starts with fresh identifiers. Both relationship ends must be provided. Confirm that the references resolve in the receiving system.
- **02011** requires one global ID or one or more complete name and value pairs for each self-managed entity, under [AASd-014](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/submodel-elements.html). Co-managed entities use the parent asset. Large ID lists and reference paths show 20 entries per page. Select a range to inspect or edit an entry. **Next missing field** returns to the first gap even if you changed pages. **Go to incomplete entry** stays within the current list. Review checks the full list. BaSyx 2.1 can add an empty `specificAssetIds` array. The independent check reports this, and a buyer who requires a match blocks delivery.
- **02020** uses [Tables 8–12 and 18–21](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Capability%20Description/1/0/3/IDTA%2002020_Submodel_Capability_Description.pdf#page=20). Choose the role, or leave it unspecified for the default *Not assigned*. If imported roles conflict, check the source and choose one role to replace them. A property container needs one representation. The form supports flat, homogeneous lists of text properties, text ranges or multilingual text. Add at least one member. A constraint set needs one or both kinds of constraint. Match **Constraint type** to its representation. The independent reader can drop an explicit false role qualifier in an imported model. Review detects the change and keeps the original value.
- **02036** describes an [outgoing event on page 10](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Product%20Change%20Notifications/1/0/1/IDTA_02036_Submodel_ProductChangeNotifications.pdf#page=10). The JSON example says `input` and `off`. Confirm the observed model path, direction and state before entering them. Every key in the path needs a value. A pasted byte order mark alone counts as blank. Clear an unused optional reference instead of leaving empty keys. Studio records the declaration without subscribing to events.
- **02021** declares `MovingPart` as a long integer with the text options Rack and Pinion. Studio leaves this conflicting optional field out. A rack drive containing it blocks delivery even after a local rename. Studio checks the JSON concept `RackMovingPart` and the PDF concept `MovingPart` in section 2.3.3.9. For **02026** and **02045**, new products use `AxisX`, `AxisY` and `AxisZ` to meet [AASd-002](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/common.html). Their semantic references stay intact.
- In **02048** and **02060**, the original files give conflicting definitions for the same identifier. Studio excludes the disputed definitions. The same applies to the inconsistent standard deviation definition in 02048 and to invalid single-letter definitions in 02026 and 02045. A request for unchanged definitions blocks delivery of these releases. Inspect **Technical details** before deciding what to share.

### Connect an asset interface

1. Choose **02017** and the release your buyer uses. Start with one protocol. Supply the interface title and the information required by that release. On import, Studio reads the interface semantic ID and the protocol URI from `supplementalSemanticIds`. For guided field matching, Studio compares the reference type and ordered keys. It retains [optional semantic metadata](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/referencing.html) separately. A unique local name can match another protocol’s example. Check the original name underneath the protocol label. Studio keeps unrecognised vendor protocols as additional elements. For guided delivery, include at least one supported interface.
2. Open **Endpoint metadata** and add a scheme in **Security definitions**. Choose the mechanism your endpoint uses. A supplier can name a definition freely within the AAS `idShort` rules. Studio uses its semantic ID and the declared mechanism to interpret it, even when its name matches a different example. Keep passwords, tokens and keys out of your draft. Studio records the declaration without contacting the device.
3. In **Security**, select a definition on that interface. With more than 20 choices, use **Search schemes** to find the original name. Search ignores case. Choosing a result uses its exact spelling. Selecting the current target again keeps the original reference, including its optional semantic metadata. Press Escape to cancel or choose **Clear reference** to remove the link. **Manage security definitions** takes you to the matching endpoint. A combination uses either `oneOf` or `allOf`, with at least two distinct references. Review rejects duplicate, dangling, cross-interface and cyclic references.
4. For CAN in 1.2 use a hexadecimal identifier through `0x1fffffff`. Supply both whole numbers for a direct mapping, an offset (0–63) and a length (1–64). Use the payload mapping for a structured object. Review checks that these alternatives are kept separate. Confirm the actual protocol behaviour with the receiver.

The note on application-specific schemes in the [IDTA 02017 endpoint definition](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Asset%20Interfaces%20Description) applies to all three releases. Imported custom definitions need their own semantic ID and a nonblank `scheme` string with the WoT SecurityScheme semantic ID. The picker lists them by their original name. Cycle checks follow model references to definitions on this endpoint. A supplier extension can refer to an external identifier with the same final name. Keep the standard definition for a built-in mechanism. Verify any vendor-specific fields with the receiving system.

**Guided fields** and **All fields** use the same file rules for a populated calendar or AutomationML project. For a link, enter an absolute HTTP or HTTPS address with a host and no embedded credentials. Studio preserves the address without fetching it. If Undo or Redo changes that file, reopen the link editor to work with the restored value. While the same file editor stays open, you can edit another field without losing the text. Choose **Apply link** before switching views, filtering fields or changing list membership. In 02067, add calendar variables in **Guided fields**.

### Attach a production calendar

In **02067**, describe `X_BREAK`, `X_PRODUCTION_DAY` and `X_MAINTENANCE` once each. Add any local extension in a separate row. Supply a specification file or link for each variable. The calendar itself is optional. For an external calendar enter its URL and confirm `text/calendar`. An attached UTF-8 `.ics` file is checked for an [iCalendar 2.0 envelope](https://www.rfc-editor.org/rfc/rfc5545#section-3.4), including its header and balanced components. Studio does not execute alarms, expand recurrence rules, subscribe to feeds or verify scheduling semantics.

### Link an AutomationML project

In **02075**, attach the original UTF-8 `.aml` project. Choose **Find IDs in this file** and identify the asset and its attribute owner. They can be different elements. Review the matching property names and choose **Link attributes**. Studio fills empty relationships with the project as owner, using the current submodel ID, file, fragment, list position and case-sensitive property name. It preserves any existing relationships. Supply each of the 21 property values separately and verify it against the project.

![Supplier Studio matches two directly declared attributes to the selected owner in the attached AutomationML project](supplier-studio-plant.png)

The service reads the [CAEX 2.15 or 3.0 project](https://www.automationml.org/about-automationml/specifications/ar-automationml-in-aas/) without loading external libraries. It offers directly declared attributes with an unambiguous exact name on an element with a UUID. The picker supports up to 2,000 elements. The file check limits XML depth and structure size. For an external project use the reference fields and verify the target independently. Enter the actual media type if known. AAS 3.1 allows it to remain absent. Studio recognises `model/vnd.automationml+xml`, `application/xml`, `text/xml` and legacy `text/plain` project declarations. It never substitutes a media type for an unknown external file. Review checks the paths, property indices and identifiers. For attached projects it checks the CAEX version and direct attribute targets too. It does not synchronise values or validate the complete CAEX schema.

### Interpret source differences

The original template and the authoring plan have separate digests. For **02017** Studio uses the protocol choices from Table 2, including the OPC UA and BACnet identifiers in 1.1, and applies the reference-list rules from each specification. For **02049** and **02050**, identical definitions with a repeated identifier share one entry. Conflicting definitions are disclosed and excluded. An original-definition requirement still blocks those records. In **02062**, repeated descriptions in one language are joined in source order. The **02075** guide follows Table 1 for the unordered attribute list and builds paths from the actual property spelling.

## Create a material record and add process variables

1. Select **02034** → **Use guided template**. Provide a product label and choose **Individual unit** or **Product type**. In the new record, enter the material number as text to preserve leading zeros. Use the actual codes from the source system. The `MaterialSystemProperties` collection is required. Each of its eight fields is optional. The base unit, product name and description accept translations. The guide keeps the exact semantic ID from the published 1.0.1 JSON and checks the fixed submodel name from [IDTA 02034, Tables 1 and 2](https://industrialdigitaltwin.org/wp-content/uploads/2024/06/IDTA-02034-1-0-Submodel_CreationAndClassificationOfMaterial.pdf#page=10).
2. Select **Add submodel** → **02066**. Search by name or standard key. Of 19 optional variables, 13 take durations and 6 take decimal quantities. Adding a group supplies its key. Enter the measured value and a comment. For example, `PT8H30M` means eight hours and thirty minutes. For a measured zero, enter `P0D` for time or `0` for quantity. A blank reading remains missing. [IDTA 02066, Table 1](https://industrialdigitaltwin.org/en/wp-content/uploads/sites/2/2026/04/IDTA-02066_Submodel_PVM.pdf#page=12) allows one to twelve fractional digits after a decimal point in seconds. A buyer who requires exact BaSyx read-back may need a narrower representation. For example, BaSyx returns `PT0S` as `P0D` and `PT60M` as `PT1H`. **Fix** takes you to the original duration. Confirm the equivalent value with your source before changing it. Studio never rounds a measurement to pass a buyer check.
3. For a whole quantity, use `1` or `1.0`. [XML Schema](https://www.w3.org/TR/xmlschema11-2/#decimal) also allows `1.`, but the bundled AAS checkers reject this spelling. Choose **Remove trailing point** to edit it explicitly. Choose a unit only if known. [IDTA 02066, section 1.6.3](https://industrialdigitaltwin.org/en/wp-content/uploads/sites/2/2026/04/IDTA-02066_Submodel_PVM.pdf#page=12) lists six units. The published 1.0.1 files omit the six unit definitions. The optional selector uses an external [QUDT](https://qudt.org/vocab/unit/) reference on `currentValue.supplementalSemanticIds` for pieces (`NUM`), kilograms (`KiloGM`), square metres (`M2`), metres (`M`), litres (`L`) or cubic metres (`M3`). It leaves the number unchanged and preserves imported references it cannot edit. Studio records values supplied by the user. It neither reads machinery nor computes KPIs.
4. Choose **Review package**. An empty guide produces a warning. A buyer may explicitly require **At least one material value** (`materials`) or **At least one process variable** (`manufacturing`). Missing required data blocks that delivery. Use **Fix** to return to the specific group and field. **Buyer ZIP** packages the checked product, its results and any buyer rules.

![Selected production time and quantity in the process variable editor](supplier-studio-variables.png)

### Compare material identifiers with your buyer

Open **Review package** and expand **IDTA 02034**. Each pair shows the exact ID in the file and its spelling in the PDF. Select the ID to copy it. Studio keeps the [1.0.1 JSON identifiers](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Creation%20and%20Classification%20of%20Materials/1/0/1/IDTA%2002034-1-0-1%20Template_BackendSpecificMaterialInformation_forAASMetamodelV3.1.json). A receiver that indexes the [PDF identifiers in Tables 1 and 2](https://industrialdigitaltwin.org/wp-content/uploads/2024/06/IDTA-02034-1-0-Submodel_CreationAndClassificationOfMaterial.pdf#page=10) may need an explicit mapping.

| Element | Published JSON 1.0.1 | PDF 1.0 |
| --- | --- | --- |
| `BackendSpecificMaterialInformation` | Ends with `/1/0` | Ends with `/1/0/` |
| `BaseUnitOfMeasure` | Begins with `ttps://` | Begins with `https://` |
| `Industry` | Repeats the entire identifier twice | Uses the identifier once |

The comparison covers references present in the submodel, including empty fields. It lists each affected element once. The buyer ZIP includes the pairs in `Review.txt` and `checks.json` under `report.materialIdDifferences`. These differences do not grant an exception to the pinned template checks. Confirm the receiving system’s mapping before sending a package.

## Prepare a product

| Task | Where to start |
| --- | --- |
| Build a digital nameplate | **New product** → Digital Nameplate 4.0 (IDTA 02006). Choose identifiers from your own system when available. |
| Add technical properties or a manual | **Add submodel** → Technical Data 2.0.4 (IDTA 02003) or Handover Documentation 2.0.3 (IDTA 02004). |
| Find a value in a PDF | **Use a datasheet**. Select a passage and target field, verify the value, then confirm. Scanned pages need selectable text first. |
| Inspect an existing product | **Open file** accepts AASX, JSON or XML. Inspect the IDs, files and supported fields. Use **Compare with report** to check an existing file against its receipt. |
| Work with a second instance | **Duplicate** assigns fresh identifiers. Check the serial number and other instance-specific values. |
| Prepare for a particular customer | Open **Buyer requirements**. Choose the versioned request, languages, format and required fields. Review the customer requirements separately from template checks. |
| Inspect changes or move work between devices | **History** → **Back up draft**. Open the private `.studio.json` file to restore a copy with the same product identifiers. Review the restored product again. |

On a narrow screen, select **Supplier Studio** to return to **Products** and use **Open file** there. Use the language switch for English or German navigation. Technical terms, upstream labels and some validation messages remain in English. A change to the interface language leaves product language values unchanged.

When you cancel **New product** or close **History** or **Use a datasheet**, focus returns to the button that opened the dialog. You can press Escape to dismiss the dialog and continue with the keyboard. If you delete a draft or add the last available submodel, focus moves to the heading of the resulting page.

**Fix** and each line under **Delivery checks** that reports a problem move focus to the field they name and open a collapsed group around it. Select the same line again to return to that field. Later changes on the page, such as adding or removing a marking, leave focus where you put it. The exception is a correction whose field is replaced or shown again. Focus then returns to it, for example when the marking file moves between **Add marking** and the file picker, or when you remove the markings with **Remove group** and add a marking again.

A product's address ends in `#product/` and its local ID. Opening that address in the browser that stores the draft opens the product. An address that names no stored product shows **Products**.

## Check a product catalogue

Choose **Import a catalogue** on an empty workspace, or go to **Products** → **Import data** when drafts already exist. Use UTF-8 CSV or a single-sheet XLSX with headings in the first row and one product per row. Check the column preview. You can choose comma, semicolon or tab even after Studio detects a CSV separator. Changing the separator reads the original file again and resets the column mapping. Convert formulas to values. Use text cells for identifiers with significant leading zeroes. Choose the source columns, attach any referenced files and review the preview. Save the mapping to reuse it with the same headings. Studio saves the mapping and products together. If another tab has already used the mapping name for different columns, choose **Edit mapping**, rename it or turn off saving, and preview the rows again.

On a repeat order, Studio offers an update when the shell and global asset IDs match a single existing product and the row can be applied safely. Inspect the proposed changes before selecting that draft. Empty cells preserve existing values. Unselected rows become separate drafts. Resolve any resulting duplicate IDs before delivery.

If you use the browser’s Back or Forward button while Studio saves a spreadsheet or deletes a draft, the dialog stays open until the write finishes. Wait for it to close before editing. If an import fails, the preview stays open with the error and the original draft stays unchanged. If another tab changed the draft, the deletion warning names that product until you dismiss it or reload. Dismissing the warning leaves the save conflict in place. Back up unsaved work before reloading. If local storage is unavailable, Studio reports a storage error.

A buyer request that finishes saving after you leave its dialog remains available in the request list. Select it again to apply it to a product.

**Check catalogue** checks up to 100 selected products. Its ZIP contains the successful files and a `manifest.json` entry for every selected row. Inspect **Exceptions** to open the corresponding products. A batch ZIP is a catalogue export. To open one of its products, extract its AASX, JSON or XML first.

## Inspect a delivery against your order

In the purchasing or quality team, keep the exact request that went out with your order. When a delivery arrives, you can check it without opening a draft or changing your product list.

1. Choose **Inspect delivery** on the Products screen. Under **Your original request**, choose the JSON you kept or select a **Saved revision**. Use a copy that you control, independent of the supplier.
2. Select the received AASX, XML, JSON or single-product **Buyer ZIP**. For a practice run, use the [pump procurement request](pump-v2.request.json) and the ZIP from [the five-rule checklist](#fulfil-a-versioned-field-checklist).
3. Choose **Inspect files**. Compare the version, format, submodels and independent reader result. The practice run should show **Passed with advice** when the optional French name is missing.
4. Choose **Save inspection** to download a JSON report. Keep it with the original request and received file. The report includes both sets of terms when present, identifiers, findings and hashes. Treat it as procurement data.

![Incoming inspection of an example pump with five submodels and three attached files. All five rules in this example are met.](incoming-inspection.png)

The screenshot uses a separate five-guide example. In the checklist, **Required** failures block delivery. **Recommended** failures appear as advice. A rule for every occurrence must hold across all matching submodels. A rule for at least one must hold at least once in each matching submodel.

For a ZIP, Studio verifies the product digest and compares the enclosed request with your original. A missing or changed request blocks the ZIP even when the name and revision match. Expand **Differences from the original** to see what changed. A bare product has no enclosed order to compare. Studio still checks it against your request. For XML the namespace supplies the version. For JSON Studio uses the ZIP declaration when available and your request otherwise.

Earlier builds could skip later occurrences from Classic. If a buyer rule covers a repeated field, inspect the original file against the original request again with the updated verifier. Compare the number of checked values with the submitted rows. Record the verifier build and its distribution digest alongside the new result. Keep the earlier receipt for comparison.

Open **File hashes and identifiers** to see exactly which files were checked. A saved revision is serialized for this check, so its byte hash can differ from a hand-formatted JSON file. The request fingerprint records the validated terms. Replacing either file clears the result.

The service evaluates the received product directly. It runs the independent reader on the original AASX after required checks pass. The independent check filters the BaSyx adapter’s diagnostic messages, which can include supplier identifiers. Limit access and retention for service and proxy logs. A report is unsigned. Confirm the sender, the physical goods and any contractual acceptance through your normal process. To edit the product, [open a file separately](#check-an-incoming-file).

## Check an incoming file

1. In a new workspace, choose **Check a file**. If you already have products,
   choose **Open file**. Select the AASX, JSON, XML or buyer ZIP. You can
   inspect it before deciding whether to save a draft.
2. Check the model result, warnings and **Attachment inventory** when files
   are present. For JSON, confirm the intended AAS version with the sender.
3. For a buyer ZIP, look for **Buyer ZIP matched** and review the enclosed
   requirements. For a separate product file, use **Compare with report**
   if the sender supplied a checks JSON. Investigate any mismatch with the
   sender before using the data.
4. Choose **Open as new draft** for an editable product. If an existing draft
   has the same IDs, review the conflict before replacing it. Packages with
   multiple shells are available for inspection only.

A matching receipt describes the file you opened. Confirm the sender separately.
See [what the checks cover](#how-to-read-the-checks) and [what to share](#what-to-share).

## Hand a product to a buyer

If your operator has set up an exchange, **Review** offers **Propose for exchange** once the product meets the applied buyer request. Another person approves it. See [Exchange with a Buyer](supplier-exchange.md).

### Pass the product type on in the Catena-X model

When the package is ready, the review can also show the product as a Catena-X part type. It names the values of the asset and its elements that the model cannot hold, and lets you download the JSON. You need a product type ID for it. See [Catena-X part type](../reference/catena-x-part-type.md).

## What to share

| File | Contents | Intended recipient |
| --- | --- | --- |
| Inspection JSON | Selected terms, enclosed terms if available, findings, identifiers and hashes | Purchasing or incoming quality team |
| AASX | The checked model and included package files | AAS consumers |
| JSON or XML | The checked model without embedded files | Consumers that request standalone data |
| Buyer ZIP | One checked product, `checks.json`, a text summary and the buyer request if used | Buyer or importer |
| Printed review | File digest, product IDs, checks and attachment details | Reviewer |
| **Save report** | Detailed receipt, changes and source notes | Internal team |
| **Back up draft** | Working copy, history, source material, buyer rules and attachments | Private recovery or transfer |

Review product data and all attached documents before sharing. Keep the editable backup and internal report private. The buyer ZIP excludes Studio's private editing history and source notes. Any content deliberately added to the product or its attachments remains part of the delivery. SHA-256 compares bytes. Sender identity requires separate verification.

For files in an imported package, Studio checks recognized PNG, JPEG, SVG and PDF declarations even if the package path has no extension. Other supplementary formats with unknown extensions can be preserved with a warning. A buyer who requires a logo or marking must receive a supported file for Studio to verify an embedded attachment. These checks cover file readability and references. The supplier remains responsible for confirming the artwork and the right to use it.

## How to read the checks

- For XML, Studio reads the model version from the namespace. JSON has no equivalent namespace, so Studio initially selects 3.1 for JSON and JSON-based AASX imports. Confirm the target with the recipient before review.
- The target selects `aas-core3.1` or `aas-core3.0`. Studio applies its supported template fields, file checks, local catalogue identity checks and selected buyer rules. Each export is serialized, reopened and compared before download.
- AASX files also go through BaSyx Python. Its result is shown separately. If the buyer requires this reader, an unsuccessful or missing second read blocks delivery. Otherwise, inspect any reader warning before sending. Standalone JSON and XML have no second AASX read.
- [AAS 3.1](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/changelog.html#_changes_v3_1_vs_v3_0_2) allows an unpopulated File to omit `contentType`. A 3.0 target can require the media type. Supply a real file and its matching media type, or omit the optional empty element when that action is available. Studio does not fabricate a media type.
- A 3.1 review lists older IEC 61360 data specification references separately. **Review references** shows the affected concept descriptions and the proposed identifier. **Update references** changes only recognized references in the draft and is unavailable if the buyer requires the originals. **Technical details** → **Definitions** → **Restore original references** reverses the change for otherwise identical pinned definitions. Custom definitions remain untouched by restoration. [IDTA 01003-a v3.1.1](https://industrialdigitaltwin.io/aas-specifications/IDTA-01003-a/v3.1.1/specification.html) lists the current ID and four deprecated aliases.
- A successful review covers the file and rules shown. It does not establish a successful customer import, global identifier uniqueness, legal compliance, the accuracy of source data or certification.

### What the independent reader checks

On 17 December 2026 we reopened all 146 archived AASX packages from the receiver exercise below. All 73 JSON and 73 XML packages passed a buyer request requiring independent read-back with BaSyx Python 2.1.0. We checked the models, identifiers and attachments, then reopened the buyer ZIPs. Every product kept its original SHA-256. [Compare each result with the earlier run](../reference/studio-reader-2026-12-17.csv).

The 22 affected packages had 108 differences across 54 distinct entity paths in 11 guides, each checked in JSON and XML. When an entity had no specific asset IDs, the BaSyx JSON writer added an empty list. The [AAS 3.1 JSON schema](https://github.com/admin-shell-io/aas-specs-metamodel/blob/v3.1.2/schemas/json/aas.json#L540-L546) requires at least one entry if the field is present. Studio omits that one empty field when encoding the BaSyx entity for comparison. It leaves the supplier file untouched.

A supplied empty list still fails the model check. Missing or changed identifiers, changed attachments and other differences still block a delivery that requires the reader. These local checks do not measure an external server’s behavior.

### Export for BaSyx Java

In the Review dialog, below the **Buyer rules** button, AASX formats show the checkbox `BaSyx Java · Set omitted list order flags to true` (German `BaSyx Java · Fehlende Angaben zur Listenreihenfolge auf „true“ setzen`). Ticking it reruns the checks. Each SubmodelElementList that omits `orderRelevant` gets `true`, and the review reports the count. Adding flags changes the file’s SHA-256. When no flag is missing, the bytes and hash stay as before. Flags you set keep their values. Editing the product or opening another one resets the checkbox to off.

Through the API, add `"writerProfile": "basyx-java-explicit-order"` to a product request on `/api/studio/review` or to each batch row. It is optional and applies to AASX only. Send the same value when requesting the delivery.

[IDTA 01001 v3.1.2](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/submodel-elements.html) gives `orderRelevant` a default of True, so writing `true` keeps each list's meaning. The profile covers list order flags alone. Other receiver differences remain, so confirm receipt in each system independently. A raw upload of the unticked file can still import differently in BaSyx Java.

### Write the default submodel kind in AASX JSON

For an AAS 3.1 buyer who requires explicit submodel kinds, choose **Write the default instance kind for submodels that omit it** in the Review dialog. This option starts off. It applies only to AASX with JSON, and you can choose one writer option at a time. Review runs again and displays how many submodels changed. A new review is also required after editing the draft.

The writer adds `"kind": "Instance"` to each submodel that omits it, following the [AAS 3.1 HasKind default](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1/spec-metamodel/common.html). It preserves the draft, explicit kinds, list flags and attached files. When the writer adds a value the product bytes and SHA-256 change. Review those bytes before delivery and retain the new receipt. Confirm file references and list ordering with the intended receiver separately.

For the API, use `"writerProfile": "aasx-json-explicit-instance"` on the product or individual batch row. A ready review reports `explicitInstanceDefaults`. Send the same writer profile, reviewed SHA-256 and applicable buyer request digest with the delivery request. A receiver must check the actual package against its own requirements.

### Verified local BaSyx recovery

When a reviewed package has to come back from a local BaSyx Java receiver, run `studio_readback`. It reads the package back from the receiver, rebuilds the AASX and checks it against the buyer terms the package was originally reviewed under. For the steps, see [Recover a reviewed AASX from local BaSyx Java](../reference/benchmarks-interoperability.md#recover-a-reviewed-aasx-from-local-basyx-java).

On 20 December 2026 we recovered 151 synthetic order and package combinations.

- 144 guide products, covering 72 guides in both JSON and XML
- The pump `P402` with one quick start and with five, each in JSON and XML
- Three Loopline orders

Strict completeness still refuses eight guides in both serializations, so we reviewed those 16 packages separately with reader-only terms. We inspected every package against its original buyer terms, and every rebuilt file was byte-identical to the reviewed package. [The results](../reference/studio-basyx-recovery-2026-12-20.csv) report raw and restored counts separately. The receiver returned all records exactly in 89 cases. Recovery accounted for representation changes in 62. These numbers apply to this pinned receiver only. This run is separate from the 15 December results below.

### What two receiving systems returned

On 15 December 2026 we tested 73 synthetic products against two receiving systems on Linux ARM64. The pump (`P402`) combined the quick starts for 02006 v4.0, 02003 v2.0.4, 02004 v2.0.3, 02034 v1.0.1 and 02066 v1.0.1. Each other product used one of the 72 on-demand guides. We exported each as AASX with JSON and with XML, checked all 146 file digests, reopened their buyer ZIPs and verified both serializations with `aas-core3.1`. The separate BaSyx Python 2.1.0 reader matched 124 packages and reported a difference in 22.

For each receiver we started a fresh container per package. We queried shells, submodels and concept descriptions, matched records by ID, then compared field presence, values and array order. An added default or a reordered array counts as a difference. The table covers model records. We checked binary attachments separately.

| Receiver | AASX with JSON | AASX with XML |
| --- | --- | --- |
| Eclipse BaSyx AAS Environment, `POST /upload` | 73 uploads accepted. All 4,392 IDs returned. 47 products matched exactly. | 73 uploads accepted. All 4,392 IDs returned. 11 products matched exactly. |
| AASX Server Blazor demo, SQLite startup import | The demo skipped all 73 packages. Its sample remained available. | 73 imports recorded. 72 submodel queries succeeded. None of the 72 complete responses matched exactly. |

[View the 146 package results as CSV](../reference/studio-receivers-2026-12-15.csv). Filter `case` by IDTA number and `format` by the serialization inside the AASX. The `~pea` suffix identifies the process equipment assembly in 02001. The `aasx_sha256` column identifies the tested file. For BaSyx Java (`java`) and AASX Server (`demo`), compare the number of records retrieved by ID (`found`) with those that matched in full (`exact`). A skipped import has zero retrieved records. The counts for a read error include only the records we could retrieve.

For example, the XML module type package and the XML process equipment assembly both returned all 28 IDs in BaSyx Java. All 28 records matched for the module type package. For the assembly, 27 matched. Check the returned values and ordering before drawing conclusions about a difference.

**Files in the pump example.** The nameplate and technical data share a logo. The marking and handover document each have their own file. In fresh instances we retrieved all four references through the attachment API. The three files matched the package bytes at all four paths in BaSyx with either format and in the demo with XML. The demo had no pump to query after it skipped JSON. The other 72 synthetic products contained no embedded files.

On the demo, one 02021 concept ID also belonged to the preloaded sample. We repeated the import in an empty directory to distinguish the two. For **02060 v1.0.2**, both the list and individual submodel requests returned HTTP 400. A diagnostic copy without the optional `AIDataset.TimeStamp` date-time range was readable. Either bound alone reproduced the error. The original XML package retained the range. Keep the original data and check the receiver before handoff.

These observations apply to the following image digests. To test your own environment, import a copy into an isolated instance, collect every result page, compare against the reviewed package and retrieve each attachment separately. [A script for this comparison](../reference/benchmarks-interoperability.md#a-receiver-you-name) sends a fictional product to a disposable receiver that you name. It was not used for the results above.

- `eclipsebasyx/aas-environment@sha256:8b4dcb8a5d1652185fb230a052a5cacd4eea58e4c79ab145e21352afe89f00b3`
- `adminshellio/aasx-server-blazor-for-demo@sha256:220a9599b359c20a096cf54b506ac5f246898e9f01e35fbd938fe1d33e25a4fe`

## Data handling and limits

Before reviewing or downloading a product or batch, Studio checks saved revisions for the whole catalogue. If another tab has saved changes, back up any unsaved work, reload this tab and run the checks again. The identity check covers this browser profile and origin only. Studio sends only matching identifiers from outside the selection for duplicate checks. If more than 5,000 identifiers match, check smaller groups or resolve duplicates first.

Browser drafts, history, mappings and preferences use IndexedDB in the current origin and profile. Close other Studio tabs before upgrading. Existing drafts keep their inline files until the next edit. After that, products with identical attachments share one copy on this device. Deleting the last saved reference removes the shared copy. Opening Studio loads the saved drafts and all distinct attachments into memory. For large catalogues with many different files, archive finished work in private backups before removing it from the workspace. Clearing site data can remove all local drafts. Browser uploads and checks use the configured editor service. The standalone Mac app uses its own local service and separate storage. Back up important drafts before changing profiles, moving devices or clearing data.

| Input | Limit |
| --- | --- |
| AASX | One supported environment, 20 MiB package and expanded content limits, up to 256 entries. Multiple shells are inspection-only. Unsupported package parts can prevent editing. |
| Model | 6 MiB including encoded inline data. The Blob picker accepts up to 1 MiB per file. Studio measures the entire model in compact UTF-8 before saving changes. An edit that would exceed the limit leaves the draft unchanged. Reduce inline content before backing up a larger existing draft. Some elements are inspection-only. |
| New file or data source | 8 MiB each. Supported attachments include PNG, JPEG, restricted SVG and PDF, plus iCalendar and AutomationML in their respective guides. Studio enforces [Pillow’s PNG text limits](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#png) on compressed text and profiles even if another renderer permits truncated images. |
| Spreadsheet | 100 data rows, 60 columns, 250,000 characters, one worksheet. Up to 36 MiB of base64-encoded attachments per import. A shared file counts once here. |
| Buyer request | 64 KiB of UTF-8 JSON. A v2 request can name up to 77 guides and 256 field rules. |
| Text PDF | 40 pages |
| Batch | Up to 100 products. Split selections larger than 36 MiB including encoded attachments, or 20 MiB of combined product downloads. A shared file counts once per selected product. |

Each server process accepts two batch reviews at a time. If both are busy, try again shortly. Cancelling a batch stops further products after the current check finishes. Server configuration may impose smaller limits. Keep the original file when working with an unfamiliar package.

The [IDTA submodel templates](https://github.com/admin-shell-io/submodel-templates) and adapted field guidance are credited to the Industrial Digital Twin Association and contributors under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The repository records upstream blob IDs, hashes and adaptations in `backend/app/services/studio/resources/NOTICE.md`. See the [AAS metamodel](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/index.html) and the [AASX package specification](https://industrialdigitaltwin.io/aas-specifications/IDTA-01005/v3.1/aasx.html) for the source rules.

## Assemble a battery passport

For technical data, search for `02035-4`. The [Part 4 specification, section 1.2](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Digital%20Battery%20Passport/4_Technical%20Data/1/0/2/IDTA%2002035-4_DBP-Part-4_TechnicalData.pdf#page=4) and its filename identify Part 4. The cover says `IDTA-02035-1`, which opens the battery nameplate in Studio.

Start with **02035-1**. Choose **Add submodel** and add the remaining six parts to the same product. Use **Switch submodel** to move between them. The generic Handover Documentation and Carbon Footprint templates share semantic IDs with parts 2 and 3. Studio distinguishes them using the reference and exact template ID. An ambiguous import cannot pass review.

Two definitions in part 4 differ from those in parts 1 and 2. Inspect the manufacturer identifier and document identifier before accepting either difference. Part 5 has an invalid StateOfCharge definition. Part 6 has an invalid MaterialComposition definition. These two definitions are excluded from new instances while the semantic references remain intact. Part 6 comes from the embedded XML in the exact published AASX. Studio does not follow external links in that source. The original package still fails the independent inspection check. If you choose **Open file** with that exact 1.0.2 AASX, Studio shows the import error and offers **Start blank guide**. This option checks the local file size and SHA-256 against the pinned source. It creates a separate product using the verified bundled plan. It never imports the rejected archive or carries over IDs, files or relationships. A changed file cannot use this shortcut.

A buyer requiring all unchanged definitions blocks delivery in these cases. Request a compatible source or agree on the definitions before exchanging the package. Review of the model and archive does not establish compliance with battery legislation or validate a reported footprint.

### Try the eight-guide example

The fictional Loopline L48 order includes the seven battery guides and
`02099-1` for passport metadata. It has 18 requirements, including a bilingual
manufacturer name, four file types, a serial number, a carbon footprint
range and the passport ID. The handover PDF, serial label, logo and product
drawing are example files. The reported values are invented for this test.

With the backend test dependencies installed, run the following from the
repository root. Choose a new or empty output directory.

```sh
PYTHONPATH=backend python -m tests.studio_battery /tmp/loopline-example
```

Open **Supplier Studio → Inspect delivery**. Choose
`backend/tests/fixtures/battery/buyer.request.json` as the original order
and `/tmp/loopline-example/aas-3.1-json.buyer.zip` as the received file.
Choose **Inspect files**. Expect **Passed with advice**, eight matching
guides and four files. The two warnings identify exclusions in Parts 5
and 6. The example uses the Part 1 manufacturer identifier definition
and the Part 2 document identifier definition when Part 4 differs. It
keeps the original order separate from the copy in the ZIP.

For a negative control, change the passport identifier rule in a **copy**
of the original order, keeping the ZIP unchanged. Inspection should return
**Delivery blocked**. If the order requires every original definition,
the conflicting definitions already prevent issuance. A successful check
covers only this order and the readers used.

## Reproduce the catalogue

Deploy the updated backend before or alongside the web build. The current client requests five quick starts and a lightweight release index with `GET /api/studio/templates?guides=v6`. It loads one plan with `GET /api/studio/guides/{number}@{version}` and verifies the SHA-256 against its bundled pins before editing. When reopening a product, Studio fetches up to four missing plans at once and checks each digest before allowing edits. The companion 02001 template uses `02001@1.0.3~pea`. The `guides=v5` endpoint returns 58 guides, `guides=v4` returns 35 guides, `guides=v3` returns 17 guides and `guides=v2` returns the five quick starts. Earlier clients calling `GET /api/studio/templates` still receive their original three guides, as does an explicit `guides=v1` request. These versions identify Studio's guide sets, independent of the IDTA release numbers. If the set is missing a guide or contains unexpected ones, the current client offers **Retry** before opening a draft.

The guide compiler copies buyer limits and operator value counts from the backend schemas into the bundled client contract. Regenerating this contract leaves the original guide and field hashes intact when their contents have not changed. The designer checks the UTF-8 size, guide count, total rules and value counts before sending a request. The service still checks exact releases, permitted operators for each field and the underlying AAS types. A request can fit the file limits and fail these checks.

Version 1 keeps its existing whitespace normalization for language codes. Version 2 requires exact tags such as `en` or `de-DE` in the file. The editor keeps regional variants distinct. The limits apply to buyer files. Some AAS template fields accept a wider range of language tags.

Deploy the backend that supports `buyerSchema=2` first. The web client checks the buyer release pins before opening saved or imported v2 instructions. Release mismatch or an unknown instruction leaves saved work untouched. Retain the original requests and draft backups. Closing older tabs allows the browser to upgrade the workspace database to version 4. The upgrade keeps all products, attachment bytes, settings and mappings. A v1-only client cannot open this database. For rollback, keep the newer client available for backup and restore, and avoid sending v2 work to an older service. Never clear browser storage as a downgrade step.

The release manifest lives in `backend/app/services/studio/resources/guide-releases.json`.
Each version adds keys to the previous version. Each pin covers the source
digest, release number, version and semantic ID. For an on-demand guide, it
also covers the exact reference, template and source IDs, source path,
definition exclusions, embedded model flag and decompressed plan digest.
The browser still checks the plan bytes against the original plan SHA-256.
When several released guides share a semantic ID, a declared template ID
must match one guide exactly, including its full semantic reference. A
guide without an ID cannot claim another guide’s ID. A single released
guide may still omit its template ID.

A staged plan stays hidden until its client release includes it. If a
product refers only to an unreleased template, Studio blocks delivery until
the corresponding rules are available. If a staged and a released guide
share an identity, check the full semantic reference and supply the exact
template ID. If both still match, delivery stays blocked until the operator
resolves the overlap. An unknown external extension still
receives a warning. Direct reviews, batch checks, file inspection and Buyer ZIP
creation verify the current registry even if the caller skipped the catalogue.
A missing registry entry or mismatched pin returns HTTP 503 when Studio
needs that release. A direct request for an unknown or unreleased guide
returns HTTP 404. Each on-demand plan is checked against its digest when
loaded. If only a plan file is missing or damaged, reviewing one affected
product returns HTTP 503.
**Check catalogue** lists the affected products in the manifest and still
packages all other products that passed. Studio reads a damaged plan only
once per batch. Retry the affected products after the operator restores the
service.
Restore the matching service image and restart its workers to reload cached
resources. Choose **Retry** to reopen the saved product.

When adding a release, retain the previous files and append a new manifest
entry with the reviewed keys and hashes. Calculate new pins with
`releases.release_pin(entry)` using a quick-start record from `catalogue()`
or a summary from the guide compiler’s in-memory `index.json`. Check the
source and plan independently before accepting a new pin. Update `Version`
and `CURRENT` in `backend/app/services/studio/releases.py`, then run the
guide compiler. It
checks the entire selection before writing `clientRelease.json`,
`buyerFieldSupport.json` and `guidePins.json`. The support report counts the
same compiled field lists that `buyerFields` in `clientRelease.json` pins,
and repeats each digest. The catalogue page uses an entry only when the
client release, the guide release and that digest all match, so do not edit
either file by hand. `--check` fails when the report differs from the
compiled fields. Keep previously released keys immutable. A corrected plan
for the same IDTA revision needs a distinct identity and an explicit draft
migration design before it can ship. The current service rejects replacement
under the old key.

After an update, reload Studio to refresh the catalogue stored in the open page. For a rollback, restore the previous web build before the previous service and reload. Keep a draft backup before rolling back. Previous builds know only the guides included with those builds. A mismatched client and service report a version error before opening a saved product.

`GET /api/studio/catalogue` serves the bundled release metadata when the catalogue opens. Loading the guides and catalogue requires no connection to GitHub or the Content Hub. Source and PDF links open externally. The Mac build packages the same resources. Use the [source notices](https://github.com/hadijannat/idta-submodel-editor/blob/main/backend/app/services/studio/resources/NOTICE.md) for attribution and original file digests.

With the repository's backend and frontend development dependencies installed, run the following from the editor repository root. The upstream checkout must contain commit `e629f8ecfa05253b0e3b3e9aa1e2307404855bdd`. The Python script reads Git objects directly and runs the probes locally. To verify the website snapshot, supply the saved English HTML from the indicated retrieval date. The exact HTML digest is recorded with the rows.

```sh
PYTHONPATH=backend python -m scripts.build_studio_catalogue /path/to/submodel-templates --check
PYTHONPATH=backend python -m scripts.build_studio_guides /path/to/submodel-templates --check
PYTHONPATH=backend python -m scripts.build_studio_reference --check
node frontend/scripts/build-idta-hub.mjs /path/to/submodels.html 2026-12-14 --check
```

The reference command reads the installed catalogue and guides offline. Run it without `--check` after rebuilding both resources to update the published release table. Review the counts and example links in the README and desktop instructions in the same change.

For an intentional update, review the upstream changes and adjust `UPSTREAM` in `backend/scripts/build_studio_catalogue.py`. Save the new [English Hub page](https://industrialdigitaltwin.org/en/content-hub/submodels) and use its actual retrieval date. Review the source file selections and instructions in `backend/scripts/studio-guides.json`. Run the corresponding commands without `--check` to rebuild the release catalogue, plans and client digests. Review the diff, guide source digests, exceptions, counts, links and notices. Rerun `backend/tests/test_studio_catalogue.py`, `backend/tests/test_studio_published.py`, frontend tests and the Supplier Studio browser suite before publishing. A metadata refresh does not automatically upgrade a guided source.
