# -*- coding: utf-8 -*-
"""Traduction de l'interface et des rapports : français (source) et anglais.

Le français est la langue du code. `_t(texte)` renvoie le texte anglais du
catalogue `i18n_en.json` quand la langue active est l'anglais, et le texte
inchangé sinon. La langue se choisit au chargement de l'extension : réglage
« Langue » du panneau, sinon langue de QGIS (français, ou anglais pour toutes
les autres). Hors de QGIS (tests du noyau), la variable TGS_LANG fait foi.
"""
import json
import os

SETTING = "GeoPhysiqueEnvironnement/language"
LANGUAGES = ("fr", "en")


def detect_language():
    env = os.environ.get("TGS_LANG", "")
    if env in LANGUAGES:
        return env
    try:
        from qgis.core import QgsApplication
        from qgis.PyQt.QtCore import QSettings
    except ImportError:
        return "fr"
    chosen = str(QSettings().value(SETTING, "auto") or "auto")
    if chosen in LANGUAGES:
        return chosen
    return "fr" if str(QgsApplication.locale() or "").lower().startswith("fr") else "en"


def load_catalog(language):
    if language != "en":
        return {}
    path = os.path.join(os.path.dirname(__file__), "i18n_en.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


LANG = detect_language()
_CATALOG = load_catalog(LANG)


def _t(text):
    """Texte dans la langue active ; un texte absent du catalogue reste en français."""
    return _CATALOG.get(text, text)
