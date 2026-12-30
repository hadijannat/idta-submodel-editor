# SPDX-License-Identifier: MPL-2.0
"""Help a supplier notice two source contradictions before handing off a model."""

import pytest
from app.services.parser import ParserService
from basyx.aas import model
from basyx.aas.adapter import aasx
from tests.test_template_requirements import _qualifier, _ref

ROOT = "https://admin-shell.io/idta/"
BOTH = "not necessary, by user interface; by setting file"
FORM = "AML File containing the complete evaluation."
SIM = "SubmodelTemplate/SimulationModels/1/1"


def _read(
    version=SIM,
    choices=BOTH,
    path="quality/private-detail.csv",
    media="text/plain",
    info=FORM,
    entry="SimulationModels/InitStateMethod/1/0",
    file_key="SimulationModels/QualityMetricFile/1/1",
    kind=model.ModellingKind.TEMPLATE,
    root_type=None,
):
    method = model.Property(
        "InitStateMethod",
        str,
        semantic_id=_ref(ROOT + entry),
        qualifier=[_qualifier("FormChoices", choices)],
    )
    quality = model.File(
        id_short="QualityMetricFile",
        value=path,
        content_type=media,
        semantic_id=_ref(ROOT + file_key),
        qualifier=[_qualifier("FormInfo", info)],
    )
    root = _ref(ROOT + version)
    if root_type:
        root = model.ModelReference(
            key=(model.Key(root_type, ROOT + version),),
            type_=(
                model.Submodel if root_type == model.KeyTypes.SUBMODEL else model.ConceptDescription
            ),
        )
    model_info = model.Submodel(
        id_="urn:test:sim",
        id_short="Example",
        kind=kind,
        semantic_id=root,
        submodel_element=[model.SubmodelElementCollection("Details", value=[method, quality])],
    )
    schema = ParserService().schema_for_submodel(
        model.DictObjectStore([model_info]), aasx.DictSupplementaryFileContainer(), model_info
    )
    assert quality.value == path and quality.content_type == media
    assert next(iter(method.qualifier)).value == choices
    return schema, [
        s for s in schema["readWarnings"] if s.startswith(("QualityMetricFile", "InitStateMethod"))
    ]


@pytest.mark.parametrize("root_type", [None, model.KeyTypes.SUBMODEL])
def test_source_conflicts_are_specific_and_preserve_the_original_suggestions(root_type):
    schema, notices = _read(root_type=root_type)
    first, second = notices
    assert "table 26" in first and "by user interface" in first
    assert "CSV" in second and "AML" in second and "private-detail" not in second
    assert not schema.get("incompleteSource")
    prop, file = schema["elements"][0]["elements"]
    assert prop["allowedValues"][0]["value"] == BOTH.split(";")[0]
    assert file["value"] == "quality/private-detail.csv"


@pytest.mark.parametrize(
    ("change", "wanted"),
    [
        ({"choices": "not necessary; by user interface; by setting file"}, "QualityMetricFile"),
        ({"choices": "one, two; three"}, "QualityMetricFile"),
        ({"entry": "unrelated"}, "QualityMetricFile"),
        ({"file_key": "unrelated"}, "InitStateMethod"),
        ({"info": "CSV file for an unrelated exercise."}, "InitStateMethod"),
        ({"path": "/aasx/assessment.aml"}, "InitStateMethod"),
        ({"media": "text/csv"}, "InitStateMethod"),
    ],
)
def test_independent_hints_follow_the_actual_source(change, wanted):
    _, notices = _read(**change)
    assert len(notices) == 1 and notices[0].startswith(wanted)


@pytest.mark.parametrize(
    "change",
    [
        {"version": "another-template"},
        {"root_type": model.KeyTypes.CONCEPT_DESCRIPTION},
        {"version": SIM + "0"},
        {"kind": model.ModellingKind.INSTANCE},
        {"choices": "not necessary; by user interface", "path": None},
    ],
)
def test_no_warning_from_a_similar_label_alone(change):
    assert not _read(**change)[1]
