"""Resume upload + parsing (keyword fallback and mocked AI). Nothing is saved."""

import io

from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.services import ai


def _upload(client: TestClient, headers, content: bytes, filename: str = "resume.pdf"):
    return client.post(
        "/resume/parse", headers=headers, files={"file": (filename, content, "application/pdf")}
    )


def _blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_sample_resume_parses_with_keyword_fallback(client: TestClient, candidate_headers, sample_resume_pdf):
    response = _upload(client, candidate_headers, sample_resume_pdf)

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "template"
    assert body["draft"]["email"] == "neha.kulkarni@example.com"
    assert body["draft"]["years_experience"] == 3
    assert {"Python", "FastAPI", "SQL", "PostgreSQL", "Docker", "Git"} <= set(body["draft"]["skills"])
    assert body["draft"]["name"] == ""  # left blank for the user to fill in
    assert "Neha Kulkarni" in body["raw_text"]


def test_recruiter_can_parse_too_and_nothing_is_saved(client: TestClient, recruiter_headers, sample_resume_pdf):
    before = len(client.get("/candidates", headers=recruiter_headers).json())
    assert _upload(client, recruiter_headers, sample_resume_pdf).status_code == 200
    assert len(client.get("/candidates", headers=recruiter_headers).json()) == before


def test_ai_parse_result_is_used_when_valid(client: TestClient, candidate_headers, sample_resume_pdf, monkeypatch):
    monkeypatch.setattr(
        ai,
        "generate_json",
        lambda prompt, schema: {"name": "Neha Kulkarni", "email": "neha.kulkarni@example.com", "skills": ["Python"]},
    )
    body = _upload(client, candidate_headers, sample_resume_pdf).json()
    assert body["source"] == "ai"
    assert body["draft"]["name"] == "Neha Kulkarni"


def test_non_pdf_is_rejected(client: TestClient, candidate_headers):
    response = _upload(client, candidate_headers, b"just some text", filename="resume.txt")
    assert response.status_code == 415
    assert response.json()["detail"] == "Please upload a PDF file."


def test_oversized_file_is_rejected(client: TestClient, candidate_headers):
    response = _upload(client, candidate_headers, b"%PDF-1.4\n" + b"0" * (5 * 1024 * 1024))
    assert response.status_code == 413
    assert "too large" in response.json()["detail"]


def test_pdf_without_text_asks_for_manual_entry(client: TestClient, candidate_headers):
    response = _upload(client, candidate_headers, _blank_pdf())
    assert response.status_code == 422
    assert response.json()["detail"] == "We couldn't read text from this PDF. Please fill the form manually."


def test_parse_requires_login(client: TestClient, sample_resume_pdf):
    assert _upload(client, {}, sample_resume_pdf).status_code == 401
