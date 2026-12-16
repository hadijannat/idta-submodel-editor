"""Walk the complete BaSyx element tree for export and inspection."""

from collections.abc import Iterable, Iterator

from basyx.aas import model


def iterate_all_elements(
    elements: Iterable[object] | None,
) -> Iterator[model.SubmodelElement]:
    """
    Yield every SubmodelElement below ``elements``, however it is nested.

    Besides collections, lists and entity statements this descends into
    relationship annotations and operation variables, so it reaches every
    element that can carry a qualifier.
    """
    if elements is None:
        return
    for element in list(elements):
        if not isinstance(element, model.SubmodelElement):
            # Older SDK releases wrap operation variables in a holder object.
            element = getattr(element, "value", None)
            if not isinstance(element, model.SubmodelElement):
                continue
        yield element
        if isinstance(element, (model.SubmodelElementCollection, model.SubmodelElementList)):
            yield from iterate_all_elements(element.value)
        elif isinstance(element, model.Entity):
            yield from iterate_all_elements(element.statement)
        elif isinstance(element, model.AnnotatedRelationshipElement):
            yield from iterate_all_elements(element.annotation)
        elif isinstance(element, model.Operation):
            for variables in (
                element.input_variable,
                element.output_variable,
                element.in_output_variable,
            ):
                yield from iterate_all_elements(variables)
