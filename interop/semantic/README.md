# Meaning through the whole chain

This is a local lab with fictional products, participants and dictionary releases. Two of the dictionary identifiers are real and their texts are made up. A third concept, for a length, is made up altogether. Nothing here says what ECLASS or the IEC publish.

`qualify_chain.py` follows five products from the dictionary to the buyer's receipt. They are the reviewed P-402 pump, the Loopline battery, a drive, a valve and a controller, each as AASX with JSON and with XML. The last three are guides of the catalogue filled with placeholders, not real products.

| Step | What is checked |
|---|---|
| Dictionary | Both identifiers fit their own kind of field. A wrong data type is reported. Another version or spelling is not found, and none is guessed |
| Product check | It uses the active release of each dictionary. In every product except the pump it finds both identifiers there, and another version of one of them in none. In the same four, two copies with one misused field each are reported with place and reason. A text cited as a length is a warning. A text in several languages kept in a simple field is only a hint |
| Package | Reading it gives back every field as the author wrote it. For the pump there is no separate author's copy, so its two packages are compared with each other |
| BaSyx | Every field and its order is the same, except for three changes that are counted. BaSyx writes out the default kind of a qualifier, may reorder named fields of an XML package, and gives attachments its own path. The rules are those of the exchange, and the bytes of the attachments are compared |
| AASX Server | Every field and its order is the same. It needs the patched image from [the receiver lab](../aasx-server/README.md) |
| Dataspace | Offer, negotiation and transfer happen once, or once more for each collision of the connectors, which the result names. The buyer gets the approved bytes, inspects them offline, and both sides hold a receipt |

`meaning.py` compares field by field and names the place and the property that changed. It reads every property, also one it does not know, and reports a second record at the same place. It repairs nothing, so a default that a receiver adds counts as a change.

The package does not say which dictionary release its author used, only the identifiers. The release appears in the result of the product check.

The pump stays exactly as reviewed. Its template writes the IEC identifier as `0112//2///61360_7#CBA031#001`, with one slash more than the dictionary. The chain keeps that spelling, finds it in no release and never joins the two. None of its definitions states a unit, so units are shown with the other four products.

Each product has a lab of its own. BaSyx keeps one definition for each identifier, and the guides of different products define some of them differently. An exchange refuses such a product. Inside one lab the former package is removed from BaSyx with all its definitions before the next format, because an exchange sends nothing if the repository already holds the same.

## Run it

It needs the prerequisites of [the connector lab](../dataspace/README.md), the buyer kit and the AASX Server image.

```bash
python interop/semantic/qualify_chain.py --kit KIT --aasx-server sha256:IMAGE_ID --output result.json
```

The comparison has its own tests, which need no lab.

```bash
PYTHONPATH=backend pytest interop/semantic
```

`dictionary_stand.py` belongs to the browser tests of the dictionary screens.
