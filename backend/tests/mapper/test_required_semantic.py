from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService
from app.services.mapper import MapperService
from app.services.parser import ParserService


def test_mapper_required_and_semantic_id():
    mapper = MapperService(
        fetcher=TemplateFetcherService(),
        parser=ParserService(),
        hydrator=HydratorService(),
    )

    field = mapper._make_target_field(
        {
            "idShort": "Foo",
            "modelType": "Property",
            "cardinality": "[1]",
            "semanticId": "urn:foo",
        },
        ["Foo"],
    )
    assert field.required is True
    assert field.semantic_id == "urn:foo"

    field_optional = mapper._make_target_field(
        {
            "idShort": "Bar",
            "modelType": "Property",
            "cardinality": "[0..1]",
            "semanticId": {"keys": [{"value": "urn:bar"}]},
        },
        ["Bar"],
    )
    assert field_optional.required is False
    assert field_optional.semantic_id == "urn:bar"


def test_mapper_list_template_id_short_none():
    mapper = MapperService(
        fetcher=TemplateFetcherService(),
        parser=ParserService(),
        hydrator=HydratorService(),
    )
    schema = [
        {
            "idShort": "Items",
            "modelType": "SubmodelElementList",
            "cardinality": "[0..*]",
            "itemTemplate": {
                "idShort": None,
                "modelType": "Property",
                "cardinality": "[1]",
                "valueType": "xs:string",
            },
        }
    ]

    fields = mapper._extract_target_fields(schema)
    assert fields
    assert fields[0].id_short_path == "Items[].value"


def test_list_member_name_is_metadata_and_not_a_form_level():
    mapper = MapperService(
        fetcher=TemplateFetcherService(),
        parser=ParserService(),
        hydrator=HydratorService(),
    )
    schema = [
        {
            "idShort": "Markings",
            "modelType": "SubmodelElementList",
            "itemTemplate": {
                "idShort": "Marking__00__",
                "modelType": "SubmodelElementCollection",
                "elements": [
                    {"idShort": "Regulation", "modelType": "Property"},
                    {
                        "idShort": "FileInfo",
                        "modelType": "SubmodelElementCollection",
                        "elements": [
                            {"idShort": "Document", "modelType": "File"},
                        ],
                    },
                ],
            },
        },
        {
            "idShort": "Codes",
            "modelType": "SubmodelElementList",
            "itemTemplate": {"idShort": "Code__00__", "modelType": "Property"},
        },
        {
            "idShort": "Names",
            "modelType": "SubmodelElementList",
            "itemTemplate": {
                "modelType": "SubmodelElementCollection",
                "elements": [
                    {"idShort": "Company", "modelType": "Property"},
                ],
            },
        },
        {"idShort": "Unspecified", "modelType": "SubmodelElementList", "items": []},
    ]
    assert [field.id_short_path for field in mapper._extract_target_fields(schema)] == [
        "Markings[].Regulation",
        "Markings[].FileInfo.Document",
        "Codes[].value",
        "Names[].Company",
    ]
