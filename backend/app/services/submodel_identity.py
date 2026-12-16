"""Select the model shown for editing and preserve local links during export."""

from collections.abc import Iterable, Iterator
from typing import TypeVar

from basyx.aas import model

from app.services.submodel_elements import iterate_all_elements

_Target = TypeVar("_Target", bound=model.Referable)


def first_shell(
    objects: Iterable[model.Identifiable],
) -> model.AssetAdministrationShell | None:
    return next(
        (obj for obj in objects if isinstance(obj, model.AssetAdministrationShell)),
        None,
    )


def _submodel_target(ref: model.ModelReference[model.Submodel]) -> str:
    """A shell must link directly to a submodel, never to a child element."""
    if (
        not isinstance(ref, model.ModelReference)
        or len(ref.key) != 1
        or ref.key[0].type != model.KeyTypes.SUBMODEL
    ):
        raise ValueError("AAS requires a direct submodel reference")
    return ref.key[0].value


def primary_submodel(
    objects: Iterable[model.Identifiable],
    shell: model.AssetAdministrationShell | None = None,
) -> model.Submodel | None:
    """Prefer a shell target, then a template identifier, then the lowest ID."""
    refs = shell.submodel if shell is not None else ()
    targets = {_submodel_target(ref) for ref in refs}
    return min(
        (obj for obj in objects if isinstance(obj, model.Submodel)),
        key=lambda obj: (
            obj.id not in targets,
            "submodeltemplate" not in obj.id.lower(),
            obj.id,
        ),
        default=None,
    )


def _retarget(
    ref: model.ModelReference[_Target], new_id: str
) -> model.ModelReference[_Target]:
    return model.ModelReference(
        key=(model.Key(model.KeyTypes.SUBMODEL, new_id), *ref.key[1:]),
        type_=ref.type,
        referred_semantic_id=ref.referred_semantic_id,
    )


def _element_links(
    store: model.DictIdentifiableStore[model.Identifiable], old_id: str
) -> Iterator[tuple[model.SubmodelElement, str, model.ModelReference]]:
    """Find model links in element values, excluding semantic and external IDs."""
    for obj in store:
        if not isinstance(obj, model.Submodel):
            continue
        for element in iterate_all_elements(obj.submodel_element):
            fields: tuple[str, ...]
            if isinstance(element, model.ReferenceElement):
                fields = ("value",)
            elif isinstance(element, model.RelationshipElement):
                fields = ("first", "second")
            elif isinstance(element, model.BasicEventElement):
                fields = ("observed", "message_broker")
            else:
                continue
            for field in fields:
                ref = getattr(element, field)
                if (
                    isinstance(ref, model.ModelReference)
                    and ref.key
                    and ref.key[0].type == model.KeyTypes.SUBMODEL
                    and ref.key[0].value == old_id
                ):
                    yield element, field, ref


def set_submodel_id(
    store: model.DictIdentifiableStore[model.Identifiable],
    submodel: model.Submodel,
    requested_id: str | None,
) -> None:
    """Validate every shell link, even when the form keeps the original ID.

    Build replacements before mutation. BaSyx indexes objects by ID at insertion
    time, so remove and reinsert through the public store API on a rename.
    """
    old_id = submodel.id
    new_id = requested_id or old_id
    if submodel not in store:
        raise ValueError("Submodel is missing from the package")
    if new_id != old_id and new_id in store:
        raise ValueError(
            "This identifier is already in use in this package. Choose a unique submodel ID."
        )

    replacements = []
    for shell in store:
        if not isinstance(shell, model.AssetAdministrationShell):
            continue
        matched = False
        for ref in shell.submodel:
            target = _submodel_target(ref)
            if target not in store or not isinstance(
                store.get_item(target), model.Submodel
            ):
                raise ValueError(
                    f"AAS submodel reference points to missing submodel: {target}"
                )
            if target == old_id:
                matched = True
        if matched and new_id != old_id:
            updated = {
                _retarget(ref, new_id) if ref.key[0].value == old_id else ref
                for ref in shell.submodel
            }
            replacements.append((shell, shell.submodel, updated))

    if new_id == old_id:
        return

    links = [
        (element, field, ref, _retarget(ref, new_id))
        for element, field, ref in _element_links(store, old_id)
    ]
    store.remove(submodel)
    try:
        submodel.id = new_id
        store.add(submodel)
        for shell, _, updated in replacements:
            shell.submodel = updated
        for element, field, _, link in links:
            setattr(element, field, link)
    except Exception:
        store.discard(submodel)
        submodel.id = old_id
        store.add(submodel)
        for shell, original, _ in replacements:
            shell.submodel = original
        for element, field, original_link, _ in links:
            setattr(element, field, original_link)
        raise
