"""The built-in roles: each name maps to phrases found in real job titles.

Anything not covered here goes in `keywords` in the config.
Hyphens in titles are treated as spaces, so "back end" also finds "back-end".
"""
import re

ROLES = {
    "software": ["software engineer", "software engineering", "software developer",
                 "software development", "application developer", "application engineer",
                 "applications developer", "programmer", "swe", "sde",
                 "c++ developer", "member of technical staff"],
    "backend": ["backend", "back end", "api engineer", "api developer", "java developer",
                "python developer", "distributed systems"],
    "frontend": ["frontend", "front end", "ui engineer", "ui developer", "web developer",
                 "web engineer", "react developer"],
    "fullstack": ["fullstack", "full stack"],
    "mobile": ["mobile engineer", "mobile developer", "ios", "android"],
    "ml": ["machine learning", "ml engineer", "ai engineer", "ai developer",
           "ai software", "applied ai", "ai ml", "deep learning",
           "computer vision", "nlp", "applied scientist"],
    "data": ["data engineer", "data engineering", "data scientist", "data science",
             "data analyst", "analytics engineer"],
    "devops": ["devops", "site reliability", "sre", "platform engineer",
               "infrastructure engineer", "cloud engineer",
               "cloud developer", "cloud software", "cloud infrastructure", "devsecops", "aws"],
    "security": ["security engineer", "security analyst", "cybersecurity", "cyber security",
                 "application security"],
    "embedded": ["embedded", "firmware"],
    "qa": ["qa", "quality assurance engineer", "software test", "test automation", "sdet"],
    "product": ["product manager", "product management"],
    "quant": ["quant", "quantitative"],
    "hardware": ["hardware engineer", "electrical engineer", "fpga", "asic", "digital design",
                 "design verification"],
}


def normalize(text: str) -> str:
    """Lowercase, with punctuation as spaces. Keeps + and # for C++ and C#."""
    return " ".join(re.sub(r"[^\w+#]+", " ", text.lower()).split())


def contains(text: str, phrase: str) -> bool:
    """Whole-word match, so "lead" does not match "leadership"."""
    phrase = normalize(phrase)
    return bool(phrase) and f" {phrase} " in f" {normalize(text)} "


def match_title(title: str, roles: list[str], keywords: list[str]) -> list[str]:
    """The reasons a title matches, or an empty list."""
    reasons = [f"{r} role" for r in roles if any(contains(title, p) for p in ROLES[r])]
    return reasons + [f'keyword "{k}"' for k in keywords if contains(title, k)]
