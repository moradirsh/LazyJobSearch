"""Reads the top yearly pay from text such as "$45.50 an hour" or "$95k - $120k"."""
import re

HOURS_A_YEAR = 2080  # 40 hours, 52 weeks


def top_yearly(pay: str) -> float | None:
    """None when it is missing or unclear, so the job is kept."""
    if re.search(r"[€£]|C\$|\b(CAD|EUR|GBP)\b", pay):
        return None
    amounts = [float(number.replace(",", "")) * (1000 if k else 1)
               for number, k in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s?([kK]\b)?", pay)]
    top = max(amounts, default=0)
    if top >= 15_000:
        return top
    if re.search(r"hour|\bhr\b", pay, re.IGNORECASE) and top < 1000:
        return top * HOURS_A_YEAR or None
    if re.search(r"month", pay, re.IGNORECASE) and top >= 1000:
        return top * 12
    return None
