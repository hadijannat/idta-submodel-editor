import io
from pathlib import Path

import pytest
from fastapi import UploadFile

from app.config import get_settings
from app.schemas.mapper import (
    MapperMode,
    MapperRecipe,
    MapperRunRequest,
    MapperSourceColumn,
    MapperSourceProfileRef,
    MapperTargetField,
    MapperTemplateRef,
    MappingItem,
)
from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService
from app.services.mapper import MapperService
from app.services.parser import ParserService


@pytest.mark.asyncio
async def test_grouped_mode_builds_list_items(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    get_settings.cache_clear()

    csv_path = Path(__file__).resolve().parents[1] / "fixtures/mapper/grouped.csv"
    data = csv_path.read_bytes()
    file = UploadFile(filename="grouped.csv", file=io.BytesIO(data))

    mapper = MapperService(
        fetcher=TemplateFetcherService(),
        parser=ParserService(),
        hydrator=HydratorService(),
    )

    profile = await mapper.profile(file, sheet=None, header_row=1, sample_rows=10)

    recipe = MapperRecipe(
        name="Grouped BOM",
        template=MapperTemplateRef(name="Demo", status="published"),
        source_profile=MapperSourceProfileRef(
            format="csv",
            header_row=profile.header_row,
            sheet=None,
            header_fingerprint=None,
        ),
        mode=MapperMode(type="grouped", group_by=["ProductId"]),
        mappings=[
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
        ],
    )

    request = MapperRunRequest(
        template_name="Demo",
        status="published",
        version=None,
        profile_id=profile.profile_id,
        recipe=recipe,
        output_format="form",
    )

    response = await mapper.run(request)

    assert response.form_data_batch is not None
    assert len(response.form_data_batch) == 2

    first = response.form_data_batch[0]
    items = first["elements"]["BillOfMaterials"]["items"]

    assert first["elements"]["ProductId"]["value"] == "P-100"
    assert len(items) == 2
    assert items[0]["elements"]["Part"]["value"] == "Bolt"
    assert items[0]["elements"]["Quantity"]["value"] == 4
    assert items[1]["elements"]["Part"]["value"] == "Nut"
    assert items[1]["elements"]["Quantity"]["value"] == 8


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("single", None),
        ("row-per-submodel", ["1-Demo.json", "2-Demo.json"]),
        ("grouped", ["2-Demo.json"]),
    ],
)
async def test_failed_mapping_excludes_exactly_the_affected_export(
    monkeypatch, tmp_path, mode, expected
):
    import json
    from zipfile import ZipFile
    from app.errors import APIError, ErrorCode

    monkeypatch.setenv("MAPPER_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    get_settings.cache_clear()
    mapper = MapperService(
        fetcher=TemplateFetcherService(),
        parser=ParserService(),
        hydrator=HydratorService(),
    )

    async def fetch(*args):
        return b"fixture"

    monkeypatch.setattr(mapper, "_fetch_template_bytes", fetch)
    monkeypatch.setattr(
        mapper.parser, "parse_aasx_to_ui_schema", lambda source: {"elements": []}
    )
    monkeypatch.setattr(
        mapper.hydrator, "hydrate_to_json", lambda source, values: json.dumps(values)
    )
    data = b"Group,Name\nA,Alpha\nB,Beta\nA,\n"
    file = UploadFile(filename="groups.csv", file=io.BytesIO(data))
    profile = await mapper.profile(file, sheet=None, header_row=1, sample_rows=5)
    recipe = MapperRecipe(
        name="Groups",
        template=MapperTemplateRef(name="Demo", status="published"),
        source_profile=MapperSourceProfileRef(format="csv", header_row=1),
        mode=MapperMode(type=mode, group_by=["Group"]),
        mappings=[
            MappingItem(
                source=MapperSourceColumn(column_name="Name", column_index=1),
                target=MapperTargetField(
                    id_short_path="SerialNumber", element_type="Property"
                ),
                required=True,
            )
        ],
    )
    request = MapperRunRequest(
        template_name="Demo",
        profile_id=profile.profile_id,
        recipe=recipe,
        output_format="json",
        row_index=3,
    )
    preview = await mapper.run(request)
    assert [(d.severity, d.row_index, d.code) for d in preview.diagnostics] == [
        ("error", 3, "required_missing")
    ]
    if expected is None:
        with pytest.raises(APIError) as raised:
            await mapper.export(request)
        assert raised.value.code == ErrorCode.VALIDATION_FAILED
        assert raised.value.detail["mapping"][0]["code"] == "required_missing"
        return
    content, _, _ = await mapper.export(request)
    with ZipFile(io.BytesIO(content)) as batch:
        assert batch.namelist() == [*expected, "errors.json"]
        errors = json.loads(batch.read("errors.json"))
        assert errors["mapping"][0]["row_index"] == 3
        assert errors["mapping"][0]["code"] == "required_missing"
        assert (
            json.loads(batch.read("2-Demo.json"))["elements"]["SerialNumber"]["value"]
            == "Beta"
        )


@pytest.fixture
def local_mapper(tmp_path, monkeypatch):
    monkeypatch.setenv("MAPPER_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    get_settings.cache_clear()
    try:
        yield MapperService(
            fetcher=TemplateFetcherService(),
            parser=ParserService(),
            hydrator=HydratorService(),
        )
    finally:
        get_settings.cache_clear()


async def _profile_local(mapper, data, header=1):
    return await mapper.profile(
        UploadFile(filename="example.csv", file=io.BytesIO(data)),
        sheet=None,
        header_row=header,
        sample_rows=5,
    )


def _mapping_for(profile, name, index=None, group=()):
    recipe = MapperRecipe(
        name="Heading identity",
        template=MapperTemplateRef(name="Demo"),
        source_profile=MapperSourceProfileRef(format="csv", header_row=1),
        mode=MapperMode(type="grouped" if group else "single", group_by=list(group)),
        mappings=[
            MappingItem(
                source=MapperSourceColumn(column_name=name, column_index=index),
                target=MapperTargetField(
                    id_short_path="SerialNumber", element_type="Property"
                ),
                required=True,
            )
        ],
    )
    return MapperRunRequest(
        template_name="Demo", profile_id=profile.profile_id, recipe=recipe
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "heading,index,code",
    [
        ("Serial", 1, "column_mismatch"),
        ("Other", 0, "missing_column"),
        ("Serial", -1, "column_out_of_range"),
        ("Serial", 3, "column_out_of_range"),
    ],
)
async def test_saved_index_must_still_match_its_column(
    local_mapper, heading, index, code
):
    profile = await _profile_local(local_mapper, b"Serial,Product\nS1,Motor\n")
    result = await local_mapper.run(_mapping_for(profile, heading, index))
    assert [(d.severity, d.code) for d in result.diagnostics] == [("error", code)]
    assert not result.form_data["elements"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "heading,index,expected",
    [
        ("part_id", None, "A"),
        ("Part ID", None, "B"),
        ("Column 3", None, "C"),
        ("part_id", 0, "A"),
        ("Part ID", 1, "B"),
    ],
)
async def test_exact_column_beats_normalized_alias(
    local_mapper, heading, index, expected
):
    profile = await _profile_local(local_mapper, b"part_id,Part ID,\nA,B,C\n")
    result = await local_mapper.run(_mapping_for(profile, heading, index))
    assert not result.diagnostics
    assert result.form_data["elements"]["SerialNumber"]["value"] == expected


@pytest.mark.asyncio
async def test_normalized_alias_only_when_unique(local_mapper):
    profile = await _profile_local(local_mapper, b"Part ID,Part-ID\nA,B\n")
    result = await local_mapper.run(_mapping_for(profile, "part_id"))
    assert [d.code for d in result.diagnostics] == ["missing_column"]
    assert not result.form_data["elements"]
    profile = await _profile_local(local_mapper, b"Part ID,Size\nA,B\n")
    result = await local_mapper.run(_mapping_for(profile, "part_id"))
    assert result.form_data["elements"]["SerialNumber"]["value"] == "A"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data,header",
    [
        (b"Name, Name \nA,B\n", 1),
        (b"Column 2,\nA,B\n", 1),
        (b"\xff\xfd", 1),
        (b"", 1),
        (b"Name\nA\n", 0),
        (b"Name\nA\n", -1),
        (b"Name\nA\n", 3),
    ],
)
async def test_failed_profile_leaves_no_upload_or_metadata(local_mapper, data, header):
    from app.errors import APIError, ErrorCode

    first = await _profile_local(local_mapper, b"Name\nRetained\n")
    upload = local_mapper.upload_dir / (first.profile_id + ".csv")
    meta = local_mapper.profile_dir / (first.profile_id + ".json")
    owned = {path: path.read_bytes() for path in (upload, meta)}
    with pytest.raises(APIError) as error:
        await _profile_local(local_mapper, data, header)
    assert error.value.code == ErrorCode.BAD_REQUEST
    assert set(local_mapper.upload_dir.iterdir()) == {upload}
    assert set(local_mapper.profile_dir.iterdir()) == {meta}
    assert all(path.read_bytes() == before for path, before in owned.items())


@pytest.mark.asyncio
@pytest.mark.parametrize("row", [b"A, ,First\nB, ,Second", b"A,1,First\nB"])
async def test_missing_group_identity_never_combines_products(local_mapper, row):
    from app.errors import APIError, ErrorCode

    profile = await _profile_local(local_mapper, b"Group,Product,Name\n" + row + b"\n")
    with pytest.raises(APIError) as exc:
        await local_mapper.run(_mapping_for(profile, "Name", 2, ["Group", "Product"]))
    assert exc.value.code == ErrorCode.BAD_REQUEST
    assert exc.value.detail["column"] == "Product"
    assert exc.value.detail["row_index"] in (1, 2)


@pytest.mark.asyncio
async def test_zero_is_a_group_value_but_not_a_row_number(local_mapper):
    from app.errors import APIError, ErrorCode

    profile = await _profile_local(local_mapper, b"Group,Name\n0,Zero\n1,One\n")
    result = await local_mapper.run(_mapping_for(profile, "Name", 1, ["Group"]))
    assert [f["elements"]["SerialNumber"]["value"] for f in result.form_data_batch] == [
        "Zero",
        "One",
    ]
    request = _mapping_for(profile, "Name", 1)
    request.row_index = 0
    with pytest.raises(APIError) as exc:
        await local_mapper.run(request)
    assert exc.value.code == ErrorCode.BAD_REQUEST


@pytest.mark.asyncio
@pytest.mark.parametrize("suffix", [".csv", ".json"])
async def test_profile_collision_preserves_earlier_files(
    local_mapper, monkeypatch, suffix
):
    from types import SimpleNamespace
    from app.services.mapper import service as module

    token = "4" * 32
    monkeypatch.setattr(module.uuid, "uuid4", lambda: SimpleNamespace(hex=token))
    folder = local_mapper.upload_dir if suffix == ".csv" else local_mapper.profile_dir
    other = folder / (token + suffix)
    other.write_bytes(b"earlier content")
    with pytest.raises(FileExistsError):
        await _profile_local(local_mapper, b"Name\nExample\n")
    assert other.read_bytes() == b"earlier content"
    assert set(local_mapper.upload_dir.iterdir()) | set(
        local_mapper.profile_dir.iterdir()
    ) == {other}


@pytest.mark.asyncio
@pytest.mark.parametrize("file_type", ["csv", "xlsx"])
async def test_cached_data_must_match_profile_even_if_headers_match(
    local_mapper, file_type
):
    """Two revisions with the same headings can describe different products."""
    from app.errors import APIError, ErrorCode

    def source(serial):
        if file_type == "csv":
            return f"Product,Serial\nMotor,{serial}\n".encode()
        import openpyxl

        book = openpyxl.Workbook()
        try:
            book.active.append(["Product", "Serial"])
            book.active.append(["Motor", serial])
            output = io.BytesIO()
            book.save(output)
            return output.getvalue()
        finally:
            book.close()

    original = source("S001")
    upload = UploadFile(filename="source." + file_type, file=io.BytesIO(original))
    profile = await local_mapper.profile(
        upload, sheet=None, header_row=1, sample_rows=5
    )
    request = _mapping_for(profile, "Serial", 1)
    response = await local_mapper.run(request)
    assert response.form_data["elements"]["SerialNumber"]["value"] == "S001"
    cached = local_mapper.upload_dir / f"{profile.profile_id}.{file_type}"
    replacement = source("S002")
    cached.write_bytes(replacement)
    with pytest.raises(APIError) as changed:
        await local_mapper.run(request)
    assert changed.value.code == ErrorCode.BAD_REQUEST
    assert "upload" in changed.value.message.lower()
    assert cached.read_bytes() == replacement
    cached.write_bytes(original)
    assert (await local_mapper.run(request)).form_data == response.form_data


@pytest.mark.asyncio
async def test_missing_source_preserves_server_file_error(local_mapper):
    """The router records this internal failure without disclosing its details."""
    profile = await _profile_local(local_mapper, b"Product,Serial\nFan,S1\n")
    cached = local_mapper.upload_dir / f"{profile.profile_id}.csv"
    cached.unlink()
    with pytest.raises(FileNotFoundError) as exc:
        await local_mapper.run(_mapping_for(profile, "Serial", 1))
    assert exc.value.filename == str(cached)


@pytest.mark.asyncio
async def test_grouped_second_sheet_uses_product_instead_of_position(local_mapper):
    import openpyxl

    book = openpyxl.Workbook()
    try:
        book.active.append(["Serial", "Produkt"])
        book.active.append(["wrong", "Other"])
        sheet = book.create_sheet("Prüfung")
        sheet.append(["Inspection list"])
        sheet.append(["Produkt", "Serial"])
        sheet.append(["Gehäuse", "S1"])
        sheet.append(["Motor", "S2"])
        sheet.append(["Gehäuse", "S1"])
        binary = io.BytesIO()
        book.save(binary)
    finally:
        book.close()
    binary.seek(0)
    profile = await local_mapper.profile(
        UploadFile(filename="products.xlsx", file=binary),
        sheet="Prüfung",
        header_row=2,
        sample_rows=5,
    )
    assert [c.name_original for c in profile.columns] == ["Produkt", "Serial"]
    request = _mapping_for(profile, "Serial", 1, group=["Produkt"])
    request.recipe.source_profile.format = "xlsx"
    request.recipe.source_profile.header_row = 2
    response = await local_mapper.run(request)
    assert response.row_count == 3
    assert not [d for d in response.diagnostics if d.severity == "error"]
    assert [
        f["elements"]["SerialNumber"]["value"] for f in response.form_data_batch
    ] == ["S1", "S2"]


def test_failed_profile_rollback_leaves_replacement_untouched(tmp_path):
    from app.services.mapper.service import _profile_file

    upload = tmp_path / "source.csv"
    other = tmp_path / "other.csv"
    other.write_bytes(b"other session")
    with pytest.raises(RuntimeError, match="stop"):
        with _profile_file(upload, b"new upload"):
            other.replace(upload)
            raise RuntimeError("stop")
    assert upload.read_bytes() == b"other session"


@pytest.mark.asyncio
async def test_old_profile_without_content_digest_requests_reupload(local_mapper):
    import json
    from app.errors import APIError, ErrorCode

    profile = await _profile_local(local_mapper, b"Product,Serial\nFan,S1\n")
    path = local_mapper.profile_dir / f"{profile.profile_id}.json"
    saved = json.loads(path.read_text())
    del saved["source_sha256"]
    path.write_text(json.dumps(saved))
    with pytest.raises(APIError) as exc:
        await local_mapper.run(_mapping_for(profile, "Serial", 1))
    assert exc.value.code == ErrorCode.BAD_REQUEST
    assert "upload" in exc.value.message.lower()
    assert json.loads(path.read_text()) == saved


@pytest.mark.asyncio
async def test_profile_and_mapping_parse_only_the_bytes_they_checked(
    local_mapper, monkeypatch
):
    from app.services.mapper.parsers import DatasetReader

    original = b"Product,Serial\nFan,S1\n"
    changed = b"Product,Serial\nFan,S2\n"

    def replace_before_parse(reader, *args, **kwargs):
        reader.file_path.write_bytes(changed)
        return read(reader, *args, **kwargs)

    read = DatasetReader.read_rows
    monkeypatch.setattr(DatasetReader, "read_rows", replace_before_parse)
    profile = await _profile_local(local_mapper, original)
    assert profile.sample_rows == [["Fan", "S1"]]
    cached = local_mapper.upload_dir / f"{profile.profile_id}.csv"
    assert cached.read_bytes() == changed
    cached.write_bytes(original)
    response = await local_mapper.run(_mapping_for(profile, "Serial", 1))
    assert response.form_data["elements"]["SerialNumber"]["value"] == "S1"
    assert cached.read_bytes() == changed


def test_missing_batch_error_locations_prevent_partial_delivery(local_mapper):
    from app.schemas.mapper import MapperDiagnostic, MapperRunResponse
    from app.errors import APIError, ErrorCode

    response = MapperRunResponse(
        mode=MapperMode(type="grouped", group_by=["Product"]),
        form_data_batch=[{"elements": {}}],
        diagnostics=[
            MapperDiagnostic(severity="error", row_index=2, message="Missing serial")
        ],
    )
    with pytest.raises(APIError) as exc:
        local_mapper._export_batch("Demo", b"", {}, response, "json")
    assert exc.value.code == ErrorCode.VALIDATION_FAILED


@pytest.mark.asyncio
async def test_mapper_number_grouped_export_holds_the_group_with_a_fraction(
    local_mapper, monkeypatch
):
    import json
    from zipfile import ZipFile

    async def fetch(*args):
        return b"fixture"

    monkeypatch.setattr(local_mapper, "_fetch_template_bytes", fetch)
    monkeypatch.setattr(
        local_mapper.parser, "parse_aasx_to_ui_schema", lambda source: {"elements": []}
    )
    monkeypatch.setattr(
        local_mapper.hydrator, "hydrate_to_json", lambda source, values: json.dumps(values)
    )
    profile = await _profile_local(
        local_mapper, b"Group,Count\nA,3\nB,9007199254740993\nA,3.7\n"
    )
    request = _mapping_for(profile, "Count", 1, group=["Group"])
    request.recipe.mappings[0].target = MapperTargetField(
        id_short_path="Count", element_type="Property", value_type="xs:integer"
    )
    request.output_format = "json"
    preview = await local_mapper.run(request)
    assert [(d.severity, d.row_index, d.code) for d in preview.diagnostics] == [
        ("error", 3, "invalid_number")
    ]
    content, _, _ = await local_mapper.export(request)
    with ZipFile(io.BytesIO(content)) as batch:
        assert batch.namelist() == ["2-Demo.json", "errors.json"]
        errors = json.loads(batch.read("errors.json"))
        assert errors["mapping"][0]["code"] == "invalid_number"
        assert errors["mapping"][0]["row_index"] == 3
        valid = json.loads(batch.read("2-Demo.json"))
        assert valid["elements"]["Count"]["value"] == "9007199254740993"
