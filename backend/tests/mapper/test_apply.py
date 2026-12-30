from app.schemas.mapper import (
    MapperSourceColumn,
    MapperTargetField,
    MapperTransform,
    MappingItem,
)
from app.services.mapper.apply import apply_mapping, apply_mapping_into


def test_apply_mapping_property():
    mapping = MappingItem(
        source=MapperSourceColumn(column_name="Weight", column_index=1),
        target=MapperTargetField(
            id_short_path="PhysicalDimensions.NetWeight",
            element_type="Property",
            value_type="xs:double",
        ),
    )

    row = ["Pump", "12.5"]
    header_map = {"Weight": 1}
    form_data, diagnostics = apply_mapping(row, [mapping], header_map, 1)

    assert not diagnostics
    assert form_data["elements"]["PhysicalDimensions"]["elements"]["NetWeight"][
        "value"
    ] == 12.5


def test_apply_mapping_list_items_grouped():
    mappings = [
        MappingItem(
            source=MapperSourceColumn(column_name="ProductId", column_index=0),
            target=MapperTargetField(
                id_short_path="ProductId",
                element_type="Property",
                value_type="xs:string",
            ),
        ),
        MappingItem(
            source=MapperSourceColumn(column_name="Part", column_index=1),
            target=MapperTargetField(
                id_short_path="BillOfMaterials[].Part",
                element_type="Property",
                value_type="xs:string",
            ),
        ),
        MappingItem(
            source=MapperSourceColumn(column_name="Quantity", column_index=2),
            target=MapperTargetField(
                id_short_path="BillOfMaterials[].Quantity",
                element_type="Property",
                value_type="xs:int",
            ),
        ),
    ]

    header_map = {"ProductId": 0, "Part": 1, "Quantity": 2}
    rows = [
        ["P-1", "Bolt", "4"],
        ["P-1", "Nut", "8"],
        ["P-2", "Washer", "16"],
    ]
    form_data = {"elements": {}}
    diagnostics = []
    for idx, row in enumerate(rows, start=1):
        diagnostics.extend(
            apply_mapping_into(
                form_data,
                row,
                mappings,
                header_map,
                idx,
                list_context={},
                preserve_existing=True,
            )
        )

    form_data.pop("_mapper_values", None)
    items = form_data["elements"]["BillOfMaterials"]["items"]

    assert len(items) == 3
    assert form_data["elements"]["ProductId"]["value"] == "P-1"
    assert items[0]["elements"]["Part"]["value"] == "Bolt"
    assert items[0]["elements"]["Quantity"]["value"] == 4
    assert items[1]["elements"]["Part"]["value"] == "Nut"
    assert items[1]["elements"]["Quantity"]["value"] == 8
    assert items[2]["elements"]["Part"]["value"] == "Washer"
    assert items[2]["elements"]["Quantity"]["value"] == 16
    assert any(d.code == "group_conflict" for d in diagnostics)


def _list_column(
    index, path, *, kind="Property", value_type="xs:string", language=None
):
    return MappingItem(
        source=MapperSourceColumn(column_name=str(index), column_index=index),
        target=MapperTargetField(
            id_short_path=path,
            element_type=kind,
            value_type=value_type,
            language=language,
        ),
        required=True,
    )


def test_columns_of_one_marking_share_a_list_item():
    columns = [
        _list_column(0, "Markings[].TypeOfConformityRegulation"),
        _list_column(1, "Markings[].MarkingFile", kind="File"),
    ]
    values = ["Example", "https://supplier.example.invalid/file.pdf"]
    form, diagnostics = apply_mapping(values, columns, {}, 1)
    assert not diagnostics
    assert form["elements"]["Markings"]["items"] == [
        {
            "elements": {
                "TypeOfConformityRegulation": {"value": values[0]},
                "MarkingFile": {"value": values[1]},
            }
        }
    ]


def test_default_item_selection_is_private_to_one_input_row():
    columns = [
        _list_column(0, "Parts[].Label"),
        _list_column(1, "Parts[].Amount", value_type="xs:int"),
    ]
    form = {"elements": {}}
    for number, row in enumerate([["A", "0"], ["B", "5"]], 1):
        assert not apply_mapping_into(form, row, columns, {}, number)
    items = form["elements"]["Parts"]["items"]
    assert [row["elements"] for row in items] == [
        {"Label": {"value": "A"}, "Amount": {"value": 0}},
        {"Label": {"value": "B"}, "Amount": {"value": 5}},
    ]


def test_parallel_lists_and_multiple_languages_share_only_their_own_row():
    columns = [
        _list_column(
            0, "Machines[].Title", kind="MultiLanguageProperty", language="de"
        ),
        _list_column(1, "Motors[].Name"),
        _list_column(
            2, "Machines[].Title", kind="MultiLanguageProperty", language="en"
        ),
        _list_column(3, "Motors[].Enabled", value_type="xs:boolean"),
    ]
    form, diagnostics = apply_mapping(["Pumpe", "X", "Pump", "false"], columns, {}, 1)
    assert not diagnostics
    machines = form["elements"]["Machines"]["items"]
    motors = form["elements"]["Motors"]["items"]
    assert len(machines) == len(motors) == 1
    assert machines[0]["elements"] == {
        "Title": {"value": {"de": "Pumpe", "en": "Pump"}}
    }
    assert motors[0]["elements"] == {
        "Name": {"value": "X"},
        "Enabled": {"value": False},
    }


def test_nested_lists_and_reversed_columns_use_the_same_source_row():
    columns = [
        _list_column(0, "Assemblies[].Parts[].Name"),
        _list_column(1, "Assemblies[].Parts[].Count", value_type="xs:int"),
        _list_column(2, "Assemblies[].Serial"),
    ]
    for order in (columns, list(reversed(columns))):
        form, diagnostics = apply_mapping(["Valve", "2", "Serial-A"], order, {}, 1)
        assert not diagnostics
        items = form["elements"]["Assemblies"]["items"]
        assert len(items) == 1
        assert items[0]["elements"]["Serial"] == {"value": "Serial-A"}
        assert items[0]["elements"]["Parts"]["items"] == [
            {"elements": {"Name": {"value": "Valve"}, "Count": {"value": 2}}}
        ]


def test_grouped_translations_survive_in_either_column_order():
    columns = [
        _list_column(0, "Name", kind="MultiLanguageProperty", language="de"),
        _list_column(1, "Name", kind="MultiLanguageProperty", language="en"),
    ]
    for mappings in (columns, list(reversed(columns))):
        form = {"elements": {}}
        for row in (1, 2):
            diagnostics = apply_mapping_into(
                form, ["Pumpe", "Pump"], mappings, {}, row, preserve_existing=True
            )
            assert not diagnostics
        assert form["elements"]["Name"]["value"] == {"de": "Pumpe", "en": "Pump"}


def test_grouped_conflicts_are_limited_to_the_same_language():
    form = {"elements": {}}
    implicit = _list_column(0, "Name", kind="MultiLanguageProperty")
    explicit = _list_column(0, "Name", kind="MultiLanguageProperty", language="en")
    translated = _list_column(1, "Name", kind="MultiLanguageProperty", language="de")
    assert not apply_mapping_into(
        form, ["Pump"], [implicit], {}, 1, preserve_existing=True
    )
    diagnostics = apply_mapping_into(
        form, ["Valve", "Pumpe"], [explicit, translated], {}, 2, preserve_existing=True
    )
    assert [(d.code, d.row_index, d.source_column) for d in diagnostics] == [
        ("group_conflict", 2, "0")
    ]
    assert form["elements"]["Name"]["value"] == {"en": "Pump", "de": "Pumpe"}


def _map_number(text, target_type, transform=None):
    item = _list_column(0, "Reading", value_type=target_type)
    item.transform = transform
    return apply_mapping([text], [item], {}, 1)


def test_mapper_number_keeps_large_integers_safe_in_json():
    for value in ("9007199254740993", "-9007199254740993", "9007199254740993.00"):
        result, diagnostics = _map_number(value, "xs:integer")
        assert not diagnostics
        assert result["elements"]["Reading"]["value"] == value.removesuffix(".00")
    result, diagnostics = _map_number(9007199254740993, "xs:integer")
    assert not diagnostics
    assert result["elements"]["Reading"]["value"] == "9007199254740993"


def test_mapper_number_cannot_truncate_or_round_a_fraction_to_an_integer():
    for text in ("3.7", "-0.001", "1.0000000000000000001", "3e-1", True):
        result, diagnostics = _map_number(text, "xs:int")
        assert "Reading" not in result["elements"]
        assert [(d.severity, d.code) for d in diagnostics] == [("error", "invalid_number")]
    for value in ("0", "2.00", "2e1", 2.0):
        result, diagnostics = _map_number(value, "xs:int")
        assert not diagnostics
        assert result["elements"]["Reading"]["value"] == int(float(value))


def test_mapper_number_exact_decimal_across_json():
    for value in ("0.123456789012345678901", "99999999999999999.91", "0." + "0" * 75 + "10101"):
        result, diagnostics = _map_number(value, "xs:decimal")
        assert not diagnostics
        assert result["elements"]["Reading"]["value"] == value
    result, diagnostics = _map_number("12.5", "xs:decimal")
    assert not diagnostics
    assert result["elements"]["Reading"]["value"] == 12.5


def test_mapper_number_rejects_nonfinite_or_excessive_values():
    for typ, value in (
        ("xs:double", "1e450"),
        ("xs:float", "-1e-380"),
        ("xs:float", "NaN"),
        ("xs:double", "inf"),
        ("xs:integer", "1e2000000"),
        ("xs:long", 2.5),
        ("xs:nonNegativeInteger", "1_000"),
        ("xs:unsignedByte", "1.5"),
        ("xs:decimal", "-" + "8" * 4301),
    ):
        result, diagnostics = _map_number(value, typ)
        assert not result["elements"]
        assert [(d.severity, d.code) for d in diagnostics] == [("error", "invalid_number")]


def test_mapper_number_checks_grouping_and_respects_typed_excel_cells():
    transform = MapperTransform(decimal=",", thousands=".")
    for value in ("1.234,50", 1234.5):
        result, diagnostics = _map_number(value, "xs:decimal", transform)
        assert not diagnostics
        assert result["elements"]["Reading"]["value"] == 1234.5
    for value in ("1.23", "12,3.456", "1.234,5e1.000", "1.2.34", "0.001."):
        result, diagnostics = _map_number(value, "xs:decimal", transform)
        assert not result["elements"]
        assert [(d.severity, d.code) for d in diagnostics] == [("error", "invalid_number")]
    transform = MapperTransform(decimal=",", thousands=",")
    result, diagnostics = _map_number("12,5", "xs:decimal", transform)
    assert not result["elements"]
    assert diagnostics[0].code == "invalid_number"


def test_mapper_number_applies_the_same_rules_to_numeric_defaults():
    transform = MapperTransform(decimal=",", thousands=".", default_value="1.000,00")
    result, diagnostics = _map_number("", "xs:integer", transform)
    assert not diagnostics
    assert result["elements"]["Reading"]["value"] == 1000
    transform.default_value = "0,5"
    result, diagnostics = _map_number(None, "xs:integer", transform)
    assert not result["elements"]
    assert diagnostics[0].code == "invalid_number"


def test_mapper_number_default_and_explicit_minimum_share_one_slot():
    items = [_list_column(i, "Speed", kind="Range", value_type="xs:float") for i in range(3)]
    items[1].target.field = "min"
    items[2].target.field = "max"
    for order, expected in ((items, 10), (items[::-1], 20)):
        form = {"elements": {}}
        diagnostics = apply_mapping_into(
            form, ["10", "20", "70"], order, {}, 1, preserve_existing=True
        )
        assert form["elements"]["Speed"] == {"min": expected, "max": 70}
        assert [(d.severity, d.code) for d in diagnostics] == [("warning", "group_conflict")]
