"""Select the model shown for editing and preserve local links during export."""

from collections.abc import Iterable, Iterator
from typing import TypeVar

from basyx.aas import model

from app.services.submodel_elements import iterate_all_elements

_Target = TypeVar("_Target", bound=model.Referable)
_LinkValue = model.ModelReference | set[model.ModelReference]
_LinkChange = tuple[model.Extension | model.SubmodelElement, str, _LinkValue, _LinkValue]


def first_shell(
    objects: Iterable[model.Identifiable],
) -> model.AssetAdministrationShell | None:
    return next(
        (obj for obj in objects if isinstance(obj, model.AssetAdministrationShell)),
        None,
    )


def _submodel_target(ref: model.ModelReference[model.Submodel]) -> str | None:
    """Only direct shell links can identify a submodel for editing."""
    if (
        isinstance(ref, model.ModelReference)
        and len(ref.key) == 1
        and ref.key[0].type == model.KeyTypes.SUBMODEL
    ):
        return ref.key[0].value
    return None


def _contains_submodel(
    store: model.DictIdentifiableStore[model.Identifiable], target: str
) -> bool:
    return target in store and isinstance(store.get_item(target), model.Submodel)


def inspect_shell_links(
    store: model.DictIdentifiableStore[model.Identifiable], submodel: model.Submodel
) -> tuple[model.AssetAdministrationShell | None, bool]:
    """Find the first shell that owns this model and flag any broken shell links."""
    owner = None
    broken = False
    for shell in store:
        if not isinstance(shell, model.AssetAdministrationShell):
            continue
        for ref in shell.submodel:
            target = _submodel_target(ref)
            if target == submodel.id and owner is None:
                owner = shell
            if target is None or not _contains_submodel(store, target):
                broken = True
    return owner, broken


def primary_submodel(
    objects: Iterable[model.Identifiable],
    shell: model.AssetAdministrationShell | None = None,
) -> model.Submodel | None:
    """Prefer a shell target, then a template identifier, then the lowest ID."""
    refs = shell.submodel if shell is not None else ()
    targets = {target for ref in refs if (target := _submodel_target(ref)) is not None}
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


def _points_to(ref: model.Reference | None, submodel_id: str) -> bool:
    return (
        isinstance(ref, model.ModelReference)
        and bool(ref.key)
        and ref.key[0].type == model.KeyTypes.SUBMODEL
        and ref.key[0].value == submodel_id
    )


def _referables(
    store: model.DictIdentifiableStore[model.Identifiable],
) -> Iterator[model.Referable]:
    for obj in store:
        yield obj
        if isinstance(obj, model.Submodel):
            yield from iterate_all_elements(obj.submodel_element)


def _local_link_changes(
    store: model.DictIdentifiableStore[model.Identifiable], old_id: str, new_id: str
) -> Iterator[_LinkChange]:
    """Stage old and new values without touching semantic or external IDs."""
    for owner in _referables(store):
        for extension in owner.extension:
            refs = extension.refers_to
            if any(_points_to(ref, old_id) for ref in refs):
                updated = {
                    _retarget(ref, new_id) if _points_to(ref, old_id) else ref for ref in refs
                }
                yield extension, "refers_to", refs, updated

        fields: tuple[str, ...]
        if isinstance(owner, model.ReferenceElement):
            fields = ("value",)
        elif isinstance(owner, model.RelationshipElement):
            fields = ("first", "second")
        elif isinstance(owner, model.BasicEventElement):
            fields = ("observed", "message_broker")
        else:
            continue
        for field in fields:
            link = getattr(owner, field)
            if _points_to(link, old_id):
                yield owner, field, link, _retarget(link, new_id)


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
            if target is None:
                raise ValueError("AAS requires a direct submodel reference")
            if not _contains_submodel(store, target):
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

    links = list(_local_link_changes(store, old_id, new_id))
    store.remove(submodel)
    try:
        submodel.id = new_id
        store.add(submodel)
        for shell, _, updated in replacements:
            shell.submodel = updated
        for owner, field, _, link in links:
            setattr(owner, field, link)
    except Exception:
        store.discard(submodel)
        submodel.id = old_id
        store.add(submodel)
        for shell, original, _ in replacements:
            shell.submodel = original
        for owner, field, original_link, _ in links:
            setattr(owner, field, original_link)
        raise
