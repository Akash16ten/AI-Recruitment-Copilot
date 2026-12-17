"""Friendly wording shown to candidates. Edit here to change what candidates see."""

from datetime import date, datetime

STATUS_LABELS = {
    "New": "Under review",
    "Shortlisted": "Shortlisted 🎉",
    "Hold": "On hold",
    "Rejected": "Not selected this time",
    "Offered": "Offer received 🎉",
    "Offer Declined": "Offer declined",
    "Hired": "Hired 🎉",
}

STATUS_COLORS = {
    "New": "blue", "Shortlisted": "green", "Hold": "orange", "Rejected": "gray",
    "Offered": "violet", "Offer Declined": "gray", "Hired": "green",
}

# Offer status (Draft|Sent|Accepted|Declined|Withdrawn|Expired) -> badge color
OFFER_COLORS = {
    "Draft": "gray", "Sent": "blue", "Accepted": "green", "Declined": "red", "Withdrawn": "gray", "Expired": "orange",
}


def nice_date(value: str | date | None) -> str:
    """'2026-12-24' or a datetime string -> '24 Dec 2026'."""
    if not value:
        return ""
    if isinstance(value, str):
        value = datetime.fromisoformat(value) if "T" in value else date.fromisoformat(value)
    return value.strftime("%d %b %Y")


def days_until(value: str) -> int:
    return (date.fromisoformat(value) - date.today()).days
