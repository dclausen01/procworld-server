"""T306: Praegung der Gegner je Inseltyp (gleiche Tabelle wie scripts/island_enemies.gd im Client; docs/plan-zukunft.md 5.1b).
Jeder Inseltyp praegt alle Gegner dort: Leben, Tempo, Schaden (Faktoren, mit der T154-Variante multipliziert, gedeckelt) und eine Spezialisierung.
Die Praegung geht nicht uebers Netz: Hub und Client rechnen sie aus dem Inseltyp (island_types.py / IslandTypes)."""

HP_CAP = 2.5       # Leben-Faktor gesamt (Variante x Insel) hoechstens
DMG_CAP = 2.0      # Schaden-Faktor gesamt hoechstens

# Typ: (Leben, Tempo, Schaden, Spezialisierung)
TYPES = {
    "heimat": (1.0, 1.0, 1.0, ""),
    "mischwald": (1.0, 1.0, 1.0, "lauern"),
    "nord": (1.2, 0.9, 1.0, "frost"),
    "tropen": (0.85, 1.15, 1.0, "gift"),
    "fels": (1.3, 0.85, 1.0, "stein"),
    "moor": (1.0, 1.0, 1.0, "nebel"),
    "vulkan": (1.4, 1.0, 1.3, "glut"),
}

LAUERN_SIGHT_DAY = 8.0   # Mischwald: Sicht tags 8 m statt 5 (SIGHT_DAY)
STONE_ARROW = 0.5        # Fels: Pfeile halber Schaden, Axt voll
MIST_DODGE = 0.1         # Moor: Pfeil-Ausweichen +0,1 (Sichtbarkeit erst ab 8 m: nur Client)
# Frost (Nord), Gift (Tropen), Glut (Vulkan) wirken auf den Spieler: nur Client (Lebenspunkte und Tempo sind lokal).


def params(isle):
    return TYPES.get(isle or "heimat", TYPES["heimat"])


def spec(isle):
    return params(isle)[3]


def hp_factor(isle, var_hp):
    """Leben-Faktor gesamt: Variante (T154) x Insel, hoechstens HP_CAP."""
    return min(var_hp * params(isle)[0], HP_CAP)


def dmg_factor(isle, var_dmg):
    return min(var_dmg * params(isle)[2], DMG_CAP)


def speed_factor(isle):
    return params(isle)[1]
