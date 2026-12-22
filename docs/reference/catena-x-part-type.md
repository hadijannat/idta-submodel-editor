# Catena-X part type from a product

A generic IDTA product does not carry Catena-X semantics. This page describes one
separate mapping that does: the part type of [CX-0126](https://catenax-ev.github.io/docs/standards/CX-0126-IndustryCorePartType)
3.0.1, in version 2.0.0 of its released model. It says what kind of part a product is.
It is not a battery passport, and it is no evidence of Catena-X compliance.

## In Supplier Studio

1. Open **Identifiers** and enter the **Product type ID**, a UUID that is the same for
   every unit of this type. If the kind of asset is **Type**, the global asset ID is used.
2. Choose **Review package**. When the file is ready, open **Catena-X part type**.
3. If the name is stated in several languages, choose one.
4. Read the list of values that are left out. **Save mapping** keeps it as a file.
5. **Download part type** saves the JSON of the released model. It stays disabled while a
   mandatory value is missing, and the screen says which one.

The part type is made from the exact file that was checked. The mapping names the digest
of that file. Studio does not send the part type to a connector: publishing it with its
own registry entry was shown in the lab only.

## What is mapped

| Part type field | Source in the product |
|---|---|
| `globalAssetId` | The asset's `assetType`, or its `globalAssetId` if the asset itself is a type. It has to be a UUID. A type that states two different ones stays unresolved |
| `manufacturerPartId` | `0173-1#02-AAO676#005` in the general information of Technical Data 2.0 |
| `nameAtManufacturer` | `0173-1#02-AAW338#003` in the same place |

- **By meaning and place, never by name.** A battery also states the part number of a
  spare cell module. That number is not used.
- **Nothing is filled in.** A missing value, a value given twice or an identifier that is
  no UUID stays unresolved with a reason, and then there is no payload.
- **The identifier of one item is not that of its type.** The unchanged P-402 pump and the
  Loopline battery name no asset type, so both stay unresolved until a person adds it. The UUID of
  the unit is not accepted as that of its type.
- **The language is a choice.** The model has room for one name. If the product states
  several languages, a person picks one and the others are reported as not carried.
- **Every value left out is listed.** That covers the asset information and the elements
  of all submodels. For the P-402 pump it is 28 values, among them the identifier of the
  single pump. A `valueId` of a mapped field is listed too. The kind of asset,
  descriptions, qualifiers and definitions of concepts are not listed.
- **One product, one section.** The general information has to be in a submodel that the
  product refers to, and may be there only once.

## Registry entry

The part type gets its own entry beside that of the product, with `assetKind` `Type` and
the specific asset ids `manufacturerId`, `manufacturerPartId` and `digitalTwinType`. The
same type always gets the same entry.

## An open point in the published sources

The released model and its schema name the aspect `PartType`. The text of CX-0126 3.0.1
still prints `PartTypeInformation`. This mapping writes `PartType` and also reads the
other name. The working group has not been asked.

## Run the check

```bash
python interop/dataspace/qualify_part_type.py --output result.json
```

It needs the [connector lab](https://github.com/hadijannat/idta-submodel-editor/tree/main/interop/dataspace)
and the packages in the testing section of `backend/requirements.txt`. The run
validates the payload against the official schema, registers and discovers the entry, and
transfers the part type and the product under two agreements. The buyer compares both,
and has to find a wrong part number and a damaged file. After the withdrawal the
entry and the offer are gone, a new negotiation ends without an agreement, and the
supplier's file place answers 403. A new transfer under the finished agreement is not
tried here. [The lab notes](https://github.com/hadijannat/idta-submodel-editor/tree/main/interop/dataspace)
say what the connector does then.

## What only outside partners can provide

- A business partner number and membership credentials. The lab uses made-up numbers.
- A test with an independently operated partner connector and registry.
- A conformity assessment for the data provider role.
- An answer on the name of the aspect.
