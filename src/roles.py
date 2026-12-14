"""Role tables, in pipeline order."""
ROLES: tuple[str, ...] = (
    "environment", "arcana", "population", "economy",
    "culture", "factions", "conflict", "continuity",
)
DOMAIN_ROLES: tuple[str, ...] = ROLES[:7]

FOLDER: dict[str, str] = {r: r for r in DOMAIN_ROLES}
FOLDER["conflict"] = "conflicts"

DISPLAY: dict[str, str] = {
    "environment": "Environment", "arcana": "Arcana", "population": "Population",
    "economy": "Economy", "culture": "Culture & Religion", "factions": "Factions",
    "conflict": "Conflict",
}

TECH_FILE: dict[str, str | None] = {r: r for r in DOMAIN_ROLES}
TECH_FILE["environment"] = None
TECH_FILE["conflict"] = "conflicts"
TECH_FILE["continuity"] = "general"

# Spec 7.4 read matrix (technology file stems).
TECH_READ: dict[str, tuple[str, ...]] = {
    "environment": ("general", "population", "economy"),
    "arcana": ("general", "arcana"),
    "population": ("general", "population", "arcana"),
    "economy": ("general", "population", "economy", "factions"),
    "culture": ("general", "culture", "arcana"),
    "factions": ("general", "population", "economy", "culture", "factions", "conflicts"),
    "conflict": ("general", "economy", "factions", "conflicts", "arcana"),
    "continuity": ("general",),
}

# The six canon files (design §1): population and conflict have none; they read general only.
CANON_STEMS: tuple[str, ...] = ("general", "environment", "arcana", "economy", "culture", "factions")
CANON_FILE: dict[str, str | None] = {r: r for r in DOMAIN_ROLES}
CANON_FILE["population"] = None
CANON_FILE["conflict"] = None
CANON_FILE["continuity"] = "general"

_BY_FOLDER = {v: k for k, v in FOLDER.items()}


def owner_of(path: str) -> str | None:
    parts = path.split("/")
    if len(parts) == 2 and parts[1].endswith(".md") and len(parts[1]) > 3:
        return _BY_FOLDER.get(parts[0])
    return None

