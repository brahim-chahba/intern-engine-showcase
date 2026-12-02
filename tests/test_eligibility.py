"""Internship classification and eligibility rules (Moroccan non-EU final-year student)."""

from __future__ import annotations

import pytest

from internship_engine.discovery.eligibility import (
    ELIGIBLE,
    INELIGIBLE,
    POSSIBLY,
    UNKNOWN,
    country_of,
    eligibility_of,
    internship_kind,
    is_relevant,
    is_tech_role,
)


@pytest.mark.parametrize(
    ("location", "country"),
    [
        ("Casablanca, Maroc", "MA"),
        ("Rabat", "MA"),
        ("Paris, France", "FR"),
        ("fr", "FR"),
        ("Lyon, Auvergne-Rhône-Alpes, France", "FR"),
        ("Amsterdam", "NL"),
        ("Zürich, Switzerland", "CH"),
        ("Remote - Europe", "REMOTE"),
        ("Remote in USA", "OTHER"),
        ("Paris, TX", "OTHER"),  # US Paris, not France
        ("Mesquite, TX", "OTHER"),
        ("Paris, Ile-de-France, FR", "FR"),
        ("New York, NY", "OTHER"),
        ("İstanbul, Türkiye", "OTHER"),
        ("", None),
        (None, None),
    ],
)
def test_country_of(location: str | None, country: str | None) -> None:
    assert country_of(location) == country


@pytest.mark.parametrize(
    ("title", "description", "kind"),
    [
        ("Stage PFE - Data Scientist (H/F)", None, "pfe"),
        ("Stage de fin d'études - Ingénieur IA", None, "pfe"),
        ("Afstudeerstage Machine Learning", None, "pfe"),
        ("ML Engineer Intern - January 2027", None, "internship"),
        ("Stage - Développeur Java", "Stage de fin d'études de 6 mois", "pfe"),
        ("Praktikum Software Engineering", None, "internship"),
        ("Werkstudent Data Engineering", None, "work_study"),
        ("Alternance - Développeur Python", None, "work_study"),
        ("Senior Backend Engineer", None, None),
        ("International Sales Manager", None, None),  # "intern" inside a word
        ("Internal Tools Engineer", None, None),
    ],
)
def test_internship_kind(title: str, description: str | None, kind: str | None) -> None:
    assert internship_kind(title, description) == kind


def test_eligibility_states() -> None:
    assert eligibility_of("MA", "pfe") == ELIGIBLE
    assert eligibility_of("FR", "internship") == POSSIBLY
    assert eligibility_of("REMOTE", "internship") == POSSIBLY
    assert eligibility_of("OTHER", "internship") == INELIGIBLE
    assert eligibility_of(None, "pfe") == UNKNOWN
    assert eligibility_of("MA", "work_study") == INELIGIBLE
    assert eligibility_of("MA", None) == INELIGIBLE


def test_is_relevant() -> None:
    assert is_relevant("Stage PFE IA", "Casablanca")
    assert is_relevant("Data Intern", "Paris, France")
    assert is_relevant("Data Intern", None)  # unknown location: keep, decide later
    assert not is_relevant("Data Intern", "San Francisco, CA")
    assert not is_relevant("Senior Data Engineer", "Paris, France")
    assert not is_relevant("Legal Intern", "Paris, France")


@pytest.mark.parametrize(
    ("title", "tech"),
    [
        ("Machine Learning & AI Internship", True),
        ("Applied Science Intern", True),
        ("Software Engineer Intern - France, Paris", True),
        ("Stage - Développeur/se java augmenté/e par l'IA", True),
        ("Stage : Ingénieur/e Système \u2013 Défense & Sécurité", True),
        ("Data & People analytics Intern - January 2027", False),  # HR analytics
        ("Legal Intern - Corporate and M&A (6 months)", False),
        ("Legal Operations Intern", False),
        ("Procurement intern", False),
        ("Partnerships Operation Intern", False),
        ("Stage Chargé(e) de Recrutement - Ile-De-France", False),
        ("IT Support Technician Intern", False),
        ("Copywriting Intern", False),
        ("Stagiaire Business Developer B2B H/F", False),
        ("STAGE - BUSINESS DEVELOPER BtoB", False),
        ("Stage Assistant(e) Développement & Préparation", False),
        ("Stage en Bio-ingénieurie / Biotechnologie", False),
        ("Stage de chargé(e) HSE H/F", False),
        ("Stage développement web - React", True),
        ("Stage Développeuse Full Stack", True),
        ("Stage; IT On-Site Support Regio Amsterdam", False),
        ("HBO/WO afstudeeropdracht Software Development", True),
    ],
)
def test_is_tech_role(title: str, tech: bool) -> None:
    assert is_tech_role(title) is tech


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Afstudeerstage AI / Machine Learning", "pfe"),
        ("Thesis internship - Data Science", "pfe"),
        ("Graduation internship Software Engineering", "pfe"),
        ("Meewerkstage Data Engineering", "internship"),
        ("HBO stage Software Development", "internship"),
        ("WO stage Artificial Intelligence", "internship"),
        ("AI internship (English speaking)", "internship"),
    ],
)
def test_dutch_internship_terms(title: str, kind: str) -> None:
    assert internship_kind(title) == kind
