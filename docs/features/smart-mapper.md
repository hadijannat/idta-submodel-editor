# Smart Mapper (CSV/XLSX Bulk Import)

Smart Mapper lets you upload a spreadsheet, map columns to template fields, and apply the results directly into the editor form. Save recipes for monthly imports and re-run with minimal setup.

![Smart Mapper Live Demo](../mapper/smart-mapper-live-demo.gif)

## Features

- **Profile CSV/XLSX headers** + sample rows with column statistics (null rate, distinct count)
- **Drag-and-drop columns** onto targets with a visual mapping canvas
- **Semantic-aware auto-mapping** suggests matches using semantic synonyms and field names
- **Map columns → idShortPath targets** (including list paths via `[]`)
- **Transformation options** per mapping: trim whitespace, decimal/thousands separators, date format
- **Import modes**: single, row-per-submodel, and grouped (build list items per group)
- **Save recipes** locally or to the server (OIDC-aware scoping)
- **Template version tracking** warns when the template has been updated since the recipe was saved
- **Dry-run preview** shows mapped values before applying to the form
- **Validation panel** flags unmapped required fields and parsing warnings

## Workflow

1. Upload a CSV or XLSX file
2. Review column profiles (sample values, null rates, distinct counts)
3. Drag columns onto template fields or use auto-suggest
4. Configure transformations if needed
5. Preview mapped values
6. Apply to form or export directly

## Apply a partial row to an existing form

**Apply to form** keeps an existing property, language or range endpoint when its mapped cell is blank and has no default. A supplied zero or false still replaces the old value. To clear an existing value, edit the field in the form. Mapped lists replace the whole list, so check the row order before applying.

A direct spreadsheet export starts from the mapping alone. It does not carry over edits from the open form.

## Check numeric values before export

Use text cells for identifiers, long integers and precise decimal readings. The mapper can preserve the digits in the uploaded file. It cannot restore digits that the spreadsheet application already rounded. Decimal and thousands separators apply to text cells. Choose different separators and use groups of three digits for thousands. Numeric cells in Excel already have a value and need no separator conversion.

An integer field accepts a whole value such as `3.0`. A fraction such as `3.7` produces an `invalid_number` error, as do invalid groupings and numbers outside the parser's limits. Fix the source cell or mapping and preview again. In a batch, check `errors.json` for the source row. An invalid number prevents export of its row or group. Other valid outputs keep their original sequence numbers.

For API clients, a mapped integer outside the safe JavaScript range can arrive as a string of digits. Exact decimal values can also arrive as text. Pass those values through unchanged. In a group, an unspecified range endpoint and an explicit `min` refer to the same minimum. Conflicting inputs keep the first value and produce a `group_conflict` warning.

## Configuration

Recipes can be saved locally (browser storage) or to the server. When OIDC authentication is enabled, server-stored recipes are scoped to the authenticated user.

## API Endpoints

- `POST /api/mapper/profile` - Profile CSV/XLSX headers + sample rows (includes column statistics)
- `POST /api/mapper/auto-suggest` - Auto-suggest column mappings using semantic matching
- `POST /api/mapper/run` - Run mapping (form or export output)
- `GET /api/mapper/recipes` - List saved recipes (scoped by OIDC user if enabled)
- `POST /api/mapper/recipes` - Save recipe to server
- `GET /api/mapper/recipes/{name}` - Fetch a recipe
- `DELETE /api/mapper/recipes/{name}` - Delete a recipe
