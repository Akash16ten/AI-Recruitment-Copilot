"""Offer letters: defaults, validation, deterministic rendering from a template, and PDF.

No AI here: offer terms, CTC and decisions are always set by people.
"""

import io
import re
from datetime import date, timedelta
from typing import Any

from app.config import CONFIG_DIR, load_json_config
from app.models import Application


class OfferValidationError(ValueError):
    """The offer can't be saved; the message is written for the recruiter."""


def settings() -> dict[str, Any]:
    return load_json_config("offer_settings.json")


def format_inr(amount: float) -> str:
    """Indian digit grouping: 1200000 -> ₹12,00,000."""
    rupees = str(int(round(amount)))
    if len(rupees) > 3:
        head, tail = rupees[:-3], rupees[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        rupees = f"{head},{tail}"
    return f"₹{rupees}"


def format_date(value: date) -> str:
    return value.strftime("%d %b %Y")  # 24 Dec 2026


def default_offer_values(application: Application, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    config = settings()
    job = application.job
    return {
        "designation": job.title,
        "department": job.department,
        "work_location": job.location,
        "joining_date": today + timedelta(days=config["default_joining_offset_days"]),
        "offer_expiry_date": today + timedelta(days=config["default_expiry_offset_days"]),
        "probation_months": config["default_probation_months"],
        "reporting_manager": "",
        "additional_terms": "",
    }


def validate_offer(values: dict[str, Any], today: date | None = None) -> None:
    today = today or date.today()
    if not str(values.get("designation", "")).strip():
        raise OfferValidationError("Please enter the designation.")
    if not values.get("annual_ctc") or values["annual_ctc"] <= 0:
        raise OfferValidationError("The annual CTC must be more than zero.")
    if values["joining_date"] <= today:
        raise OfferValidationError("The joining date must be in the future.")
    if values["offer_expiry_date"] < today:
        raise OfferValidationError("The offer expiry date can't be in the past.")
    if values["offer_expiry_date"] >= values["joining_date"]:
        raise OfferValidationError("The offer must expire before the joining date.")
    if not 0 <= values.get("probation_months", 0) <= 24:
        raise OfferValidationError("Probation must be between 0 and 24 months.")


def render_letter(values: dict[str, Any], candidate_name: str, today: date | None = None) -> str:
    """Fill backend/config/offer_letter_template.md. Same input -> same letter."""
    template = (CONFIG_DIR / "offer_letter_template.md").read_text(encoding="utf-8")
    fields = {
        "company_name": settings()["company_name"],
        "offer_date": format_date(today or date.today()),
        "candidate_name": candidate_name,
        "designation": values["designation"],
        "department": values["department"] or "the",
        "work_location": values["work_location"] or "To be confirmed",
        "reporting_manager": values["reporting_manager"] or "To be confirmed",
        "annual_ctc": format_inr(values["annual_ctc"]),
        "joining_date": format_date(values["joining_date"]),
        "offer_expiry_date": format_date(values["offer_expiry_date"]),
        "probation_months": values["probation_months"],
        "additional_terms": (values.get("additional_terms") or "").strip() or "None.",
    }
    return template.format_map(fields)


# ---------- PDF ----------
def _inline(text: str) -> str:
    """Escape for reportlab's mini-HTML, then turn **bold** into <b>bold</b>."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)


def render_pdf(letter_text: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    config = settings()
    styles = getSampleStyleSheet()
    # The built-in fonts have no rupee sign, so write "Rs." in the PDF.
    body = letter_text.replace("₹", "Rs. ")

    def decorate(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 13)
        canvas.drawString(20 * mm, A4[1] - 15 * mm, config["company_name"])
        canvas.setFont("Helvetica-Oblique", 8)
        canvas.drawCentredString(A4[0] / 2, 10 * mm, config["pdf_footer"])
        canvas.restoreState()

    story: list[Any] = []
    for raw in body.splitlines():
        line = raw.rstrip()
        if not line:
            story.append(Spacer(1, 4))
        elif line.startswith("# "):
            story.append(Paragraph(_inline(line[2:]), styles["Title"]))
        elif line.startswith("## "):
            story.append(Paragraph(_inline(line[3:]), styles["Heading3"]))
        elif line.startswith("- "):
            story.append(Paragraph(_inline(line[2:]), styles["Normal"], bulletText="•"))
        else:
            story.append(Paragraph(_inline(line), styles["Normal"]))
    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer, pagesize=A4, topMargin=25 * mm, bottomMargin=20 * mm,
        title="Offer letter", author=config["company_name"],
    ).build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
