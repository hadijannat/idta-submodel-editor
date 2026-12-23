"""A local template name may only read files directly in the local template folder."""

import shutil
from pathlib import Path

import pytest

from app.services.fetcher import TemplateFetcherService

SAMPLE = Path(__file__).parent / "fixtures" / "aasx" / "minimal-example.aasx"


@pytest.fixture
def folder(tmp_path):
    """The template folder with one template, and a second file next to the folder."""
    local = tmp_path / "local"
    (local / "sub").mkdir(parents=True)
    for target in (
        local / "My Vorlage 1.0.aasx",
        local / "sub" / "inner.aasx",
        tmp_path / "outside.aasx",
    ):
        shutil.copy(SAMPLE, target)
    return local


@pytest.fixture
def fetcher(folder, tmp_path):
    return TemplateFetcherService(
        cache_dir=tmp_path / "cache", local_templates_dir=folder
    )


@pytest.mark.asyncio
async def test_local_template_is_read(fetcher):
    assert (
        await fetcher.fetch_template_aasx("local/My Vorlage 1.0") == SAMPLE.read_bytes()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name",
    ["../outside", "{parent}/outside", "sub/../../outside", "sub/inner", "../missing"],
)
async def test_name_cannot_leave_the_folder(fetcher, folder, name):
    """The answer is the same whether or not the other file exists."""
    name = name.format(parent=folder.parent)
    with pytest.raises(ValueError, match="^Local template not found: "):
        await fetcher.fetch_template_aasx(f"local/{name}")
