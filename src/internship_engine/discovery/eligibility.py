"""Internship classification and eligibility for a Moroccan final-year (PFE) student.

Pure functions over title/location text. The rules follow the source integration guide:
keep ``eligible`` / ``possibly_eligible`` / ``ineligible`` / ``unknown`` apart, and never
infer visa sponsorship from an office location or equal-opportunity text.

* Morocco internships are ``eligible``.
* France / Netherlands / Switzerland / nearby EU internships are ``possibly_eligible``:
  a non-EU student needs a training agreement (convention de stage) and a visa or permit.
* Remote roles open to Europe/EMEA/worldwide are ``possibly_eligible``.
* Roles that are not internships (permanent jobs, Werkstudent, alternance/apprenticeship,
  which require local residency and a work-study contract), and internships located
  only elsewhere (US, Asia…), are ``ineligible``.
"""

from __future__ import annotations

import re

ELIGIBLE = "eligible"
POSSIBLY = "possibly_eligible"
INELIGIBLE = "ineligible"
UNKNOWN = "unknown"

#: Countries we target, with the place names that identify them (lowercase).
_COUNTRY_WORDS: dict[str, tuple[str, ...]] = {
    "MA": (
        "morocco",
        "maroc",
        "casablanca",
        "rabat",
        "tanger",
        "tangier",
        "marrakech",
        "marrakesh",
        "agadir",
        "fes",
        "fès",
        "kenitra",
        "kénitra",
        "oujda",
        "meknes",
        "benguerir",
        "ben guerir",
        "el jadida",
        "mohammedia",
    ),
    "FR": (
        "france",
        "paris",
        "lyon",
        "toulouse",
        "nantes",
        "bordeaux",
        "lille",
        "marseille",
        "montpellier",
        "rennes",
        "grenoble",
        "strasbourg",
        "nice",
        "sophia antipolis",
        "courbevoie",
        "la défense",
        "la defense",
        "issy",
        "boulogne-billancourt",
        "rouen",
        "annecy",
        "colomiers",
        "levallois",
        "puteaux",
        "saint-denis",
        "ile-de-france",
        "île-de-france",
        "le plessis-robinson",
        "massy",
        "vélizy",
        "velizy",
        "aix-en-provence",
    ),
    "NL": (
        "netherlands",
        "nederland",
        "amsterdam",
        "rotterdam",
        "utrecht",
        "eindhoven",
        "the hague",
        "den haag",
        "delft",
        "leiden",
        "groningen",
    ),
    "CH": (
        "switzerland",
        "schweiz",
        "suisse",
        "zurich",
        "zürich",
        "geneva",
        "genève",
        "geneve",
        "lausanne",
        "basel",
        "bâle",
        "bern",
        "berne",
        "lugano",
        "zug",
    ),
    "BE": ("belgium", "belgique", "brussels", "bruxelles", "antwerp", "ghent"),
    "LU": ("luxembourg",),
    "DE": ("germany", "deutschland", "berlin", "munich", "münchen", "hamburg", "frankfurt"),
    "ES": ("spain", "españa", "madrid", "barcelona"),
}
#: ISO codes some ATS return as the whole location ("fr", "FR").
_ISO = {code.casefold(): code for code in _COUNTRY_WORDS}
_EUROPE = {"FR", "NL", "CH", "BE", "LU", "DE", "ES"}
#: "Paris, TX" is not France: a trailing US state code (or the US itself) wins.
_US_STATE = re.compile(
    r",\s*(AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|"
    r"MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\b"
)
_US = re.compile(r"\b(usa|u\.s\.a?\.?|united states)\b", re.I)
_REMOTE_OPEN = re.compile(r"\b(remote|anywhere|worldwide|emea|europe|eu)\b", re.I)
_REMOTE = re.compile(r"\b(remote|télétravail|teletravail|anywhere)\b", re.I)

_PFE = re.compile(
    r"\b(pfe|fin d['\u2019]?\s?études|fin d['\u2019]?\s?etudes|end[- ]of[- ]studies|final[- ]year|"
    r"graduation|afstudeer\w*|master'?s? thesis|thesis internship|abschlussarbeit|stage de fin)\b",
    re.I,
)
_INTERNSHIP = re.compile(
    r"\b(intern|interns|internship|stage|stages|stagiaires?|pfa|praktikum|pflichtpraktikum|"
    r"stagiair|meewerkstage|trainee|traineeship|tirocinio|tirocinante|prácticas|practicas|"
    r"becario|estágio|estagio|staż|praktyki)\b",
    re.I,
)
#: Target role families (AI/ML, data, software, cloud/DevOps, security engineering, research).
_TECH = re.compile(
    r"\b(ai|ia|ml|llm|nlp|genai|rag|mlops|data|machine learning|deep learning|"
    r"computer vision|vision|software|logiciel|d[ée]veloppeu\w*|"
    r"d[ée]veloppement (?:logiciel|web|mobile|informatique|d.applications?|full)\w*|"
    r"developer|dev|engineer\w*|"
    r"ing[ée]nieur\w*|backend|back-end|frontend|front-end|full[- ]?stack|devops|cloud|sre|"
    r"cyber\w*|scien\w*|research\w*|python|java|informatique|it|syst[eè]me\w*|systems?|"
    r"embedded|embarqu\w*|r&d|algorithm\w*|quant\w*|analytics)\b",
    re.I,
)
#: Non-technical functions that tech words above can appear next to ("Legal Data Intern").
_NON_TECH = re.compile(
    r"\b(legal|juridique|lawyer|sales|commercial\w*|marketing|growth|hr|rh|human resources|"
    r"recrut\w*|recruit\w*|talent|procurement|achats?|finance|financial|comptab\w*|"
    r"accounting|account executive|business development|communication|copywrit\w*|"
    r"partnerships?|office|general secretary|people|customer success|support technician|"
    r"business develop\w*|bizdev|bio\w*|chimi\w*|chemi\w*|qualité|quality|hse|"
    r"mécani\w*|mechanical|génie civil|btp|thermique|bâtiment|batiment|"
    r"it support|on-site support|helpdesk|help desk|"
    r"service ?desk|support informatique)\b",
    re.I,
)
_WORK_STUDY = re.compile(
    r"\b(werkstudent\w*|alternance|alternant\w*|apprenti\w*|apprentice\w*)\b", re.I
)


def country_of(location: str | None) -> str | None:
    """ISO country of a location string among the targeted ones, ``"OTHER"`` if it names a
    place we don't target, or ``None`` if there is no usable location."""
    if not location or not location.strip():
        return None
    if _US_STATE.search(location) or _US.search(location):
        return "OTHER"
    text = location.casefold().strip()
    if text in _ISO:
        return _ISO[text]
    for code, words in _COUNTRY_WORDS.items():
        if any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text) for w in words):
            return code
    if _REMOTE.search(text):
        return "REMOTE" if _REMOTE_OPEN.search(text) and not _us_only(text) else "OTHER"
    return "OTHER"


def _us_only(text: str) -> bool:
    return bool(re.search(r"\b(usa|us|united states|canada|india)\b", text)) and not re.search(
        r"\b(europe|emea|worldwide|anywhere)\b", text
    )


def internship_kind(title: str, description: str | None = None) -> str | None:
    """``"pfe"``, ``"internship"``, ``"work_study"`` or ``None`` (not an internship).

    Uses the title first; a description can only upgrade an internship to PFE.
    """
    if _WORK_STUDY.search(title) and not _INTERNSHIP.search(title):
        return "work_study"
    if _PFE.search(title):
        return "pfe"
    if _INTERNSHIP.search(title):
        if description and _PFE.search(description):
            return "pfe"
        return "internship"
    return None


def eligibility_of(country: str | None, kind: str | None) -> str:
    """Eligibility state for a Moroccan non-EU final-year student (see module docstring)."""
    if kind not in ("pfe", "internship"):
        return INELIGIBLE
    if country == "MA":
        return ELIGIBLE
    if country in _EUROPE or country == "REMOTE":
        return POSSIBLY
    if country == "OTHER":
        return INELIGIBLE
    return UNKNOWN


def mentions_tech(text: str) -> bool:
    """Any tech role word in a longer text (employer campaigns that list several domains)."""
    return bool(_TECH.search(text))


def is_tech_role(title: str) -> bool:
    """A role in the candidate's field (AI, data, software, cloud, research), by its title."""
    return bool(_TECH.search(title)) and not _NON_TECH.search(title)


def is_relevant(title: str, location: str | None, description: str | None = None) -> bool:
    """Worth storing at all: a tech internship that is not clearly out of reach."""
    if not is_tech_role(title):
        return False
    kind = internship_kind(title, description)
    return eligibility_of(country_of(location), kind) != INELIGIBLE
