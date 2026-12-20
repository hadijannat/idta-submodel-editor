"""Regression tests for PDF export dependency compatibility behavior."""

from __future__ import annotations

from importlib.metadata import version as package_version
from pathlib import Path
import sys
import types

import pytest

from app.services.hydrator import PDFExportService


_TEMPLATE_DIR = str(Path(__file__).resolve().parents[1] / "app" / "templates")


class _FakeHTML:
    def __init__(self, string: str, url_fetcher) -> None:
        self.string = string
        self.url_fetcher = url_fetcher

    def write_pdf(self) -> bytes:
        return b"%PDF-FAKE"


def _install_fake_pdf_modules(monkeypatch, pdf_class: type) -> types.SimpleNamespace:
    from weasyprint import URLFetcher

    fake_weasyprint = types.ModuleType("weasyprint")
    fake_weasy_pdf = types.SimpleNamespace(pydyf=types.SimpleNamespace(PDF=pdf_class))
    fake_weasyprint.HTML = _FakeHTML
    fake_weasyprint.URLFetcher = URLFetcher
    fake_weasyprint.pdf = fake_weasy_pdf

    fake_pydyf = types.ModuleType("pydyf")
    fake_pydyf.PDF = pdf_class

    monkeypatch.setitem(sys.modules, "weasyprint", fake_weasyprint)
    monkeypatch.setitem(sys.modules, "pydyf", fake_pydyf)

    return fake_weasy_pdf


def test_generate_pdf_adds_compat_shim_for_noarg_pydyf(monkeypatch) -> None:
    class NoArgPDF:
        def __init__(self) -> None:
            self.version = None
            self.identifier = None

    fake_weasy_pdf = _install_fake_pdf_modules(monkeypatch, NoArgPDF)
    service = PDFExportService(template_dir=_TEMPLATE_DIR)

    result = service.generate_pdf({"elements": []}, "pdf_report.html")

    assert result == b"%PDF-FAKE"
    assert fake_weasy_pdf.pydyf.PDF is not NoArgPDF

    compat_pdf = fake_weasy_pdf.pydyf.PDF("1.7", b"id-123")
    assert compat_pdf.version == b"1.7"
    assert compat_pdf.identifier == b"id-123"


def test_generate_pdf_keeps_constructor_when_pydyf_has_args(monkeypatch) -> None:
    class ArgPDF:
        def __init__(self, version: bytes = b"1.7", identifier=None) -> None:
            self.version = version
            self.identifier = identifier

    fake_weasy_pdf = _install_fake_pdf_modules(monkeypatch, ArgPDF)
    service = PDFExportService(template_dir=_TEMPLATE_DIR)

    result = service.generate_pdf({"elements": []}, "pdf_report.html")

    assert result == b"%PDF-FAKE"
    assert fake_weasy_pdf.pydyf.PDF is ArgPDF


def test_generate_pdf_with_real_pydyf_012_contract() -> None:
    """Exercise the installed WeasyPrint/pydyf integration, not just fakes."""

    from packaging.version import Version
    from weasyprint import pdf as weasy_pdf

    pydyf_version = Version(package_version("pydyf"))
    assert Version("0.12.1") <= pydyf_version < Version("0.13")

    original_pdf_class = weasy_pdf.pydyf.PDF
    try:
        pdf_bytes = PDFExportService(template_dir=_TEMPLATE_DIR).generate_pdf(
            {"elements": []},
            "pdf_report.html",
        )
    finally:
        weasy_pdf.pydyf.PDF = original_pdf_class

    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000
    assert b"%%EOF" in pdf_bytes[-128:]


def test_report_treats_supplier_values_as_text_and_blocks_resource_loading(monkeypatch) -> None:
    import weasyprint

    class InspectReport(_FakeHTML):
        def write_pdf(self) -> bytes:
            assert "Pump &lt;b&gt;Series&lt;/b&gt; &amp; motor" in self.string
            assert "A &amp; B" in self.string
            with pytest.raises(ValueError, match="disallowed protocol"):
                self.url_fetcher.fetch("data:text/plain,example")
            return super().write_pdf()

    monkeypatch.setattr(weasyprint, "HTML", InspectReport)
    data = {
        "idShort": "A & B",
        "elements": [
            {"modelType": "Property", "idShort": "Name", "value": "Pump <b>Series</b> & motor"}
        ],
    }
    assert PDFExportService(template_dir=_TEMPLATE_DIR).generate_pdf(data) == b"%PDF-FAKE"


def test_default_report_is_resolved_relative_to_the_application(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert (Path(PDFExportService().template_dir) / "pdf_report.html").is_file()
