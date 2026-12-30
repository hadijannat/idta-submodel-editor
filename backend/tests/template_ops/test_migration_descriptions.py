# SPDX-License-Identifier: MPL-2.0
"""A complete description can travel with a draft. Reader losses still block it."""

import hashlib
from unittest.mock import AsyncMock

import pytest

from app.schemas.template_ops import FormDataMigrationRequest
from app.services.parser import ParserService
from app.services.template_ops.migration_check import _files
from app.services.template_ops.migration_service import MigrationService
from tests.test_classic_description_lines import FORM, NOTES, package


async def migrate(source, target, parser):
    fetcher = AsyncMock()
    fetcher.fetch_template_aasx.side_effect = [source, target]
    request = FormDataMigrationRequest(
        source_template="Notes",
        target_template="Notes",
        source_version="1.0.1",
        target_version="1.0.2",
        source_sha256=hashlib.sha256(source).hexdigest(),
        form_data=FORM,
    )
    return await MigrationService(fetcher, parser).migrate_form_data(request)


@pytest.mark.parametrize("fmt", ["json", "xml"])
@pytest.mark.parametrize("side", ["source", "target", "both"])
@pytest.mark.asyncio
async def test_preserved_description_does_not_block_a_verified_migration(fmt, side):
    repeated = package(fmt, NOTES)
    single = package(fmt, [("en", "One note")])
    parser = ParserService()
    (notice,) = parser.parse_aasx_to_ui_schema(repeated)["readWarnings"]
    assert "2 additional" in notice
    result = await migrate(
        single if side == "target" else repeated,
        single if side == "source" else repeated,
        parser,
    )
    assert result.can_apply and result.target_verified and not result.warnings
    assert result.migrated_form_data["elements"]["Label"]["value"] == "product value"
    assert _files(repeated) == {}


@pytest.mark.parametrize("fmt", ["json", "xml"])
@pytest.mark.parametrize("side", ["source", "target"])
@pytest.mark.asyncio
async def test_unpreserved_description_still_needs_review(fmt, side):
    blocked = package(fmt, [("en", "a" * 512), ("en", "b" * 511)])
    preserved = package(fmt, NOTES)
    result = await migrate(
        blocked if side == "source" else preserved,
        blocked if side == "target" else preserved,
        ParserService(),
    )
    assert not result.can_apply
    assert "A selected package has unresolved reader warnings." in result.warnings
    with pytest.raises(ValueError, match="Incomplete package read"):
        _files(blocked)


@pytest.mark.asyncio
async def test_the_same_words_in_an_ordinary_warning_still_block_migration():
    class WithAnotherWarning(ParserService):
        def parse_aasx_to_ui_schema(self, data, **kwargs):
            result = super().parse_aasx_to_ui_schema(data, **kwargs)
            if result["readWarnings"]:
                result["readWarnings"].append(str(result["readWarnings"][0]))
            return result

    data = package("json", NOTES)
    result = await migrate(data, data, WithAnotherWarning())
    assert not result.can_apply
    assert "A selected package has unresolved reader warnings." in result.warnings
