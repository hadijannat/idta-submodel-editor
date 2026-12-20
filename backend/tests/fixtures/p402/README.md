# P-402 Acceptance Fixtures

Synthetic acceptance references for offline and isolated tests only.

## one-json and one-xml

- `one-json.aasx` was captured on 20 December 2026 from the Supplier Studio Open example P-402.
- The supplier confirmed postal code 52062 from the example catalogue.
- It uses the default Buyer A nameplate with serial and link.
- Opting into BaSyx Java produced the same bytes as the default.
- The XML variant uses its own XML buyer order. Studio reviewed and exported the same pump again under those terms.
- Both contain 37 records and 2 SVG files.

## five-json and five-xml

- Uses the same synthetic pump plus the Studio `attachTemplate` function for the bundled quick starts 02003, 02004, 02034 and 02066.
- Submodel IDs are deterministic.
- Required fields are filled with synthetic values.
- Optional manufacturing values were not filled.
- Includes a fictional PDF quality handover.
- Contains 136 records and 3 attachments.
- The reader passed.

## Request Files

The file names `json.request.json` and `xml.request.json` are mandatory. Preserve them.

## Checksums

The hashes identify these reviewed packages.

| Code | Format | Records | Package SHA-256 |
|------|--------|---------|-----------------|
| five | json | 136 | `26e68f191cecc7d429dbf3a8831f5736c96803ae50495c808c79d72811ceaa8a` |
| five | xml | 136 | `217a98d7b3b1cc854ca5d408171e34fd801b4be95b45c660701cfe1838ee1440` |
| one | json | 37 | `2ff987490f5787052135debddcaaeaf34c30e048fd4e6bfe882e9891039da0f4` |
| one | xml | 37 | `5e110bd832478366dd7c1a42dfa2a2b35a803bee80cd3edc92e85672885c718f` |

The December 15 receiver report used earlier examples with different hashes.
