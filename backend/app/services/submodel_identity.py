"""Select the model shown for editing and preserve local links during export."""

from collections.abc import Iterable, Iterator, MutableSet
from typing import TypeVar

from basyx.aas import model

from app.services.submodel_elements import iterate_all_elements
from app.utils.concept_inventory import InSourceOrder

_Target = TypeVar("_Target", bound=model.Referable)
_LinkValue = model.ModelReference | MutableSet[model.ModelReference]
_LinkChange = tuple[
    model.Extension | model.SubmodelElement | model.AssetAdministrationShell,
    str,
    _LinkValue,
    _LinkValue,
]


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
        key=(model.Key(ref.key[0].type, new_id), *ref.key[1:]),
        type_=ref.type,
        referred_semantic_id=ref.referred_semantic_id,
    )


def _points_to(ref: model.Reference | None, old_id: str, root: model.KeyTypes) -> bool:
    return (
        isinstance(ref, model.ModelReference)
        and bool(ref.key)
        and ref.key[0].type == root
        and ref.key[0].value == old_id
    )


def _referables(
    store: model.DictIdentifiableStore[model.Identifiable],
) -> Iterator[model.Referable]:
    for obj in store:
        yield obj
        if isinstance(obj, model.Submodel):
            yield from iterate_all_elements(obj.submodel_element)


def _link_fields(owner: model.Referable, old_id: str) -> tuple[str, ...]:
    if isinstance(owner, model.AssetAdministrationShell) and owner.id != old_id:
        # Keep the new shell's own provenance on the source identifier.
        return ("derived_from",)
    if isinstance(owner, model.ReferenceElement):
        return ("value",)
    if isinstance(owner, model.RelationshipElement):
        return ("first", "second")
    if isinstance(owner, model.BasicEventElement):
        return ("observed", "message_broker")
    return ()


def _list_links(owner: model.Referable, source: str) -> Iterator[tuple[int, str, model.Reference]]:
    for extension in owner.extension:
        for ref in extension.refers_to:
            yield id(extension), "refers_to", ref
    for field in _link_fields(owner, source):
        yield id(owner), field, getattr(owner, field)


def list_targets(
    store: model.DictIdentifiableStore[model.Identifiable], submodel: model.Submodel
) -> dict[tuple[int, str, tuple[str, ...]], model.Referable | None]:
    """Capture each local list row addressed by a model link, including nested lists."""
    targets = {}
    for owner in _referables(store):
        for origin, field, ref in _list_links(owner, submodel.id):
            if not _points_to(ref, submodel.id, model.KeyTypes.SUBMODEL):
                continue
            for index, key in enumerate(ref.key[1:-1], 1):
                if key.type != model.KeyTypes.SUBMODEL_ELEMENT_LIST:
                    continue
                path = tuple(k.value for k in ref.key[1:index + 2])
                try:
                    row = submodel.get_referable(path)
                except (KeyError, ValueError, TypeError):
                    row = None
                targets[origin, field, path] = row
    return targets


def check_list_targets(
    before: dict, store: model.DictIdentifiableStore[model.Identifiable], submodel: model.Submodel
) -> None:
    """An unchanged positional link must still address the same retained row."""
    if not before:
        return
    for key, row in list_targets(store, submodel).items():
        if before.get(key) is not None and before[key] is not row:
            raise ValueError(
                "A list edit would change or remove the target of an existing model link. "
                "Update the reference or restore the original row order."
            )


def _local_link_changes(
    store: model.DictIdentifiableStore[model.Identifiable],
    old_id: str,
    new_id: str,
    root: model.KeyTypes = model.KeyTypes.SUBMODEL,
) -> Iterator[_LinkChange]:
    """Stage old and new values without touching semantic or external IDs."""
    for owner in _referables(store):
        for extension in owner.extension:
            refs = extension.refers_to
            if any(_points_to(ref, old_id, root) for ref in refs):
                updated = InSourceOrder(
                    _retarget(ref, new_id) if _points_to(ref, old_id, root) else ref
                    for ref in refs
                )
                yield extension, "refers_to", refs, updated

        fields = _link_fields(owner, old_id)
        for field in fields:
            link = getattr(owner, field)
            if _points_to(link, old_id, root):
                yield owner, field, link, _retarget(link, new_id)


def valid_new_identifier(value: object) -> bool:
    """Apply the same lexical checks to an instance ID and a standalone rename."""
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 2048
        and value.isprintable()
        and value == value.strip()
    )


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
    new_id = old_id if requested_id is None or requested_id == "" else requested_id
    if submodel not in store:
        raise ValueError("Submodel is missing from the package")
    if new_id != old_id:
        # Some published concept IDs have trailing spaces. Treat an ambiguous
        # rename as a conflict without normalizing any identifier in the source.
        if isinstance(new_id, str) and any(
            obj is not submodel and obj.id.strip() == new_id.strip() for obj in store
        ):
            raise ValueError(
                "This identifier is already in use in this package. Choose a unique submodel ID."
            )
        if not valid_new_identifier(new_id):
            raise ValueError(
                "Submodel identifier must be 1–2048 printable characters without outer spaces."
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
            updated = InSourceOrder(
                _retarget(ref, new_id) if ref.key[0].value == old_id else ref
                for ref in shell.submodel
            )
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


def set_shell_id(
    store: model.DictIdentifiableStore[model.Identifiable],
    shell: model.AssetAdministrationShell,
    new_id: str,
) -> None:
    """Reindex the shell and retarget local model references, preserving external IDs."""
    old_id = shell.id
    if shell not in store or new_id in store:
        raise ValueError(
            "The AAS must be in the package and its new identifier must be unique."
        )
    links = list(
        _local_link_changes(
            store, old_id, new_id, model.KeyTypes.ASSET_ADMINISTRATION_SHELL
        )
    )
    store.remove(shell)
    try:
        shell.id = new_id
        store.add(shell)
        for owner, field, _, link in links:
            setattr(owner, field, link)
    except Exception:
        store.discard(shell)
        shell.id = old_id
        store.add(shell)
        for owner, field, original_link, _ in links:
            setattr(owner, field, original_link)
        raise
