"""Generate sample_data/sample_resume.pdf (a fictional resume for demos).

Dev-only (needs reportlab from backend/requirements-dev.txt). Run from the repo root:
    python sample_data/make_sample_resume.py
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

OUTPUT = Path(__file__).resolve().parent / "sample_resume.pdf"

SECTIONS = [
    ("Title", "Neha Kulkarni"),
    ("Normal", "Nagpur, India &middot; neha.kulkarni@example.com &middot; (fictional person for demos)"),
    ("Heading2", "Summary"),
    ("Normal", "Backend developer with 3 years of experience building Python web services and REST APIs. "
               "Enjoys clean code, good tests and reliable deployments."),
    ("Heading2", "Skills"),
    ("Normal", "Python, FastAPI, Flask, SQL, PostgreSQL, Git, Docker, pytest, Linux"),
    ("Heading2", "Experience"),
    ("Normal", "<b>Software Engineer</b>, Orangewave Labs (fictional), Pune &mdash; 2022 to present. "
               "Builds REST APIs in FastAPI for an internal billing platform backed by PostgreSQL."),
    ("Heading2", "Projects"),
    ("Normal", "<b>Invoice Service</b>: FastAPI service generating monthly invoices from PostgreSQL data, "
               "packaged with Docker. Covered by pytest unit tests."),
    ("Normal", "<b>Log Search Tool</b>: a Flask app that indexes application logs and lets support staff "
               "search them; deployed on an internal Linux server."),
    ("Heading2", "Education"),
    ("Normal", "B.Tech in Computer Science, Vidarbha Institute of Technology (fictional), 2021"),
]


def main() -> None:
    styles = getSampleStyleSheet()
    story = []
    for style, text in SECTIONS:
        story += [Paragraph(text, styles[style]), Spacer(1, 6)]
    SimpleDocTemplate(str(OUTPUT), pagesize=A4, title="Sample resume (fictional)").build(story)
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
