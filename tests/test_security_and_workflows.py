import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from pypdf import PdfReader, PdfWriter

from smartpdf.files import ToolError, read_pdf
from smartpdf.render import renderer


def test_redaction_rebuilds_pages_without_original_objects(run, samples, tmp_path):
    source = tmp_path / "confidential.pdf"
    writer = PdfWriter(clone_from=samples[0])
    writer.add_metadata({"/Author": "Private Metadata"})
    writer.add_attachment("private.txt", b"confidential payload")
    writer.write(source)
    target, count = run("redact", [source], {"area": "0,0,0.9,0.3", "pages": "1", "dpi": "144"})
    assert count == 1
    verified = read_pdf(target)
    assert len(verified.pages) == 2
    assert not verified.attachments and verified.metadata.author != "Private Metadata"
    assert not any(page.extract_text() for page in verified.pages)
    with renderer(target) as pdf, pdf.page(0, dpi=72) as image:
        assert image.getpixel((80, 60)) == (0, 0, 0)
        assert image.getpixel((340, 300)) == (255, 255, 255)


def test_interactive_and_flattened_acroform(run):
    specification = json.dumps(
        {
            "fields": [
                {"name": "student"},
                {"name": "checked", "type": "checkbox"},
                {"name": "subject", "type": "dropdown", "options": ["Math", "Art"]},
                {"name": "level", "type": "radio", "options": ["One", "Two"]},
            ]
        }
    )
    form, count = run("create-form", options={"specification": specification})
    assert count == 4
    fields = read_pdf(form).get_fields()
    assert {value["/FT"] for value in fields.values()} == {"/Tx", "/Btn", "/Ch"}
    values = '{"student":"Lina","checked":true,"subject":"Art","level":"Two"}'
    filled, _ = run("fill-form", [form], {"values": values})
    result, _ = run("form-values", [filled])
    assert json.loads(result.read_text(encoding="utf-8")) == {
        "student": "Lina",
        "checked": "/Yes",
        "subject": "Art",
        "level": "/Two",
    }
    for reference in read_pdf(filled).pages[0]["/Annots"]:
        widget = reference.get_object()
        assert widget.get("/AP", {}).get("/N") is not None
    flattened, _ = run("fill-form", [filled], {"values": "{}", "flatten": "true"}, filename="flattened.pdf")
    assert not PdfReader(flattened).get_fields()
    assert "Lina" in read_pdf(flattened).pages[0].extract_text()
    with renderer(flattened) as pdf, pdf.page(0, dpi=72) as image:
        assert image.width > 500
    with pytest.raises(ToolError, match="Unknown form field"):
        run("fill-form", [form], {"values": '{"bad":"value"}'})


def test_pkcs12_signature_and_local_trust(run, samples, tmp_path):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SmartPDF test only")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(private_key, hashes.SHA256())
    )
    pfx = tmp_path / "sample.pfx"
    password = b"temp-cert-password"
    pfx.write_bytes(
        pkcs12.serialize_key_and_certificates(
            b"SmartPDF test", private_key, certificate, None, serialization.BestAvailableEncryption(password)
        )
    )
    pem = tmp_path / "trusted.pem"
    pem.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    signed, count = run("sign", samples[:1], {"certificate": str(pfx), "password": password.decode()})
    assert count == 1
    report, count = run("verify-signature", [signed], {"trust": str(pem)})
    statuses = json.loads(report.read_text(encoding="utf-8"))["signatures"]
    assert count == len(statuses) == 1
    assert statuses[0]["signed_bytes_intact"] and statuses[0]["cryptographically_valid"]


def test_workflow_presets_and_saved_configs(run, samples):
    exported, steps = run("workflow", samples, {"preset": "merge-number-watermark"})
    with ZipFile(exported) as archive:
        assert steps == 3
        assert len(PdfReader(BytesIO(archive.read("result.pdf"))).pages) == 3
        report = json.loads(archive.read("workflow-report.json"))
        assert [step["tool"] for step in report] == ["merge", "numbers", "watermark"]
    saved, _ = run("save-workflow", options={"steps": '[{"tool":"text"}]'})
    exported, steps = run("workflow", samples[:1], {"configuration": str(saved)})
    with ZipFile(exported) as archive:
        assert steps == 1
        assert "Alpha" in archive.read("result.txt").decode()
    with pytest.raises(ToolError, match="passwords cannot be stored"):
        run("save-workflow", options={"steps": '[{"tool":"protect","options":{"password":"secret"}}]'})


def test_local_summary_and_ranked_search(run, samples):
    summary, lines = run("summary", samples[:1], {"chapters": "true", "length": "1"})
    assert lines == 2
    assert "(page 1)" in summary.read_text(encoding="utf-8")
    result, matches = run("search", samples[:1], {"query": "astronomy", "limit": "1"})
    hits = json.loads(result.read_text(encoding="utf-8"))
    assert matches == 1 and hits[0]["page"] == 1


def test_ollama_adapters_with_synthetic_responses(run, samples, monkeypatch):
    from smartpdf import intelligence

    monkeypatch.setattr(intelligence, "_ollama", lambda *args: "The night sky (page 1).")
    answer, count = run("ask", samples[:1], {"question": "What does astronomy study?"})
    assert count == 1 and "Retrieved pages: 1" in answer.read_text(encoding="utf-8")
    translated, _ = run("translate", samples[:1], {"language": "English"})
    assert "The night sky" in read_pdf(translated).pages[0].extract_text()
