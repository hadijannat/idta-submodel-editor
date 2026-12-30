# Supported Element Types

The editor supports the following AAS SubmodelElement types:

| Element Type | Editing Support |
|--------------|-----------------|
| Property | Full |
| SubmodelElementCollection | Full (recursive) |
| SubmodelElementList | Full (add/remove items) |
| MultiLanguageProperty | Full (tabbed interface) |
| File | Full (path/URL + content type) |
| Range | Full (min/max) |
| ReferenceElement | Full |
| Entity | Full |
| Blob | Partial (upload/download + content type + payload edit) |
| RelationshipElement | Full (first/second reference editing) |
| AnnotatedRelationshipElement | Partial (first/second + annotation value editing) |
| Operation | Read-only |
| Capability | Display name and description in multiple languages |
| BasicEventElement | Direction, state, message topic and intervals |

## Element Type Details

### Property
Standard key-value fields with type validation based on `valueType` (string, int, double, boolean, etc.). Integers beyond 2^53 and long decimals keep every digit. See [exact numbers](../features/template-requirements.md#exact-numbers).

### SubmodelElementCollection
Container element rendered as a collapsible section. Supports unlimited nesting depth.

### SubmodelElementList
Ordered list of elements with add/remove controls. Supports typed items and cardinality constraints.

### MultiLanguageProperty
Language-tagged strings rendered with a tabbed interface for multiple locales.

### File
File reference with path/URL input and MIME type selector. Supports upload or external URL.

### Range
Min/max value pair with numeric validation. The two ends are compared digit for digit for an integer type and for `xs:decimal`, and as doubles for any other type. One end may stay blank.

### ReferenceElement
Reference to external AAS elements with key chain editing.

### Entity
Entity with global/self-managed asset ID and statements collection. A
self-managed entity is identified by its asset ID, so the Global Asset ID is
required for it; templates usually leave it empty for you to fill in.

### Blob
Editable payload and content type. Supports upload/download and `base64:` payloads for binary data.

### RelationshipElement
Editable `first` and `second` references.

### AnnotatedRelationshipElement
Editable relationship references plus annotation value editing for available annotation elements.

### Operation
Rendered as read-only metadata because invocation is runtime-dependent and not part of template value hydration.


### Capability

A capability declares an ability. It has no scalar value. Edit its own display
name and description by language. The editor keeps definitions in the concept
dictionary separate. An empty string removes one translation, while an omitted
language stays unchanged. Use the existing spelling of each language tag.
The editor accepts up to 128 characters in a name and 1023 in a description.

### BasicEventElement

The [AAS 3.1.2 event model](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/submodel-elements.html)
is experimental. Classic edits the declaration saved in the file. It never
publishes an event, activates a device or contacts a broker. The observed target,
message broker and last update remain read-only. Renaming the enclosing submodel
still updates references pointing to it.

An input event cannot have a maximum interval. Clear any existing maximum
explicitly before exporting it as an input. An empty string also clears an
optional message topic or minimum interval. The editor accepts non-negative
durations that the SDK can preserve exactly, such as `P0D`, `PT1M30S` or
`PT0.5S`. Use at most six fractional digits. If setting both intervals,
order the calendar months and fixed time components independently. The editor
does not assume a month has a fixed number of days.

The following partial form changes the German name of one capability and
makes one event an input. Other translations and optional fields survive.

```json
{
  "elements": {
    "Pick": { "capability": { "displayName": { "de": "Greifen" } } },
    "Signal": { "event": { "direction": "input", "maxInterval": "" } }
  }
}
```

The same checks run before validation and when generating the model. A template
can mark a declaration read-only. The editor then preserves the source.

## Repeatable Elements

Many templates let an element occur several times without using a list: the
element has a cardinality of `ZeroToMany` or `OneToMany` and every occurrence
is a sibling with an idShort of its own. In the form such an element has an
"Add another ..." button, and each further occurrence can be removed again.
The first occurrence is the element itself and cannot be removed.

This applies to elements directly inside the submodel, a collection or an
entity. Items of a `SubmodelElementList` repeat through their list. The editor
keeps the original number of operations, capabilities and basic events.

In form data the further occurrences are listed on the element:

```json
{
  "elements": {
    "Phone": {
      "value": "+49 30 1234",
      "occurrences": [{ "value": "+49 30 5678" }]
    }
  }
}
```

Each occurrence has the same shape as the element and is validated like it.
The schema marks such elements with `repeatable: true`, and `occurrences` on
any other element is a validation error.

On export every occurrence becomes a sibling right after the element. Its
idShort continues the counter of the template (`Mode__00__` is followed by
`Mode__01__`); an idShort without a counter gets one appended, so `Phone` is
followed by `Phone__01__`. A new occurrence starts empty and does not inherit
example values from the template.

## Reading Templates

Published templates are read as they are, including content that the AAS
metamodel only accepts in a finished submodel:

- a self-managed entity whose asset ID is still to be entered
- a list declared with an abstract element type (`SubmodelElement`,
  `DataElement`, `EventElement`) that holds elements of different types
- a qualifier type that is repeated on one element (the first one is used)
- package parts that are marked as external although they are in the package

The schema endpoints return `readWarnings` for missing elements, shortened
names, broken shell links and packages that contain more than one submodel.
The editor shows
these notices in **Configure Instance**, **Fill Fields** and **Review & Export**.
Check the full package and resolve any missing data before sharing it.

![A package notice reports shortened names and the five submodels included in a delivery.](../features/template-package-notices.png)
