# -*- coding: utf-8 -*-
"""Rapport de bassin versant : une synthèse PDF illustrée, prête à annexer à un mémoire."""
import os

from qgis.PyQt.QtCore import QUrl

from ..core.morphometry import FIELD_LABELS
from ..i18n import _t
from .report import _h, write_pdf
from .statistics import APP_NAME, AUTHOR, fmt

KEY_FIGURES = ("aire_km2", "perim_km", "z_min", "z_max", "pente_moy", "lcp_km", "strahler_max", "dens_drain",
               "kc_gravelius", "tc_giandotti_h")
SECTIONS = (
    ("Forme du bassin", ("aire_km2", "perim_km", "long_km", "larg_moy_km", "kc_gravelius", "rf_forme", "re_allong",
                         "rc_circul")),
    ("Relief", ("z_min", "z_max", "z_moy", "denivele_m", "pente_moy", "pente_max", "rapport_relief", "ruggedness",
                "melton", "integ_hyps")),
    ("Réseau hydrographique", ("long_reseau_km", "dens_drain", "nb_cours_eau", "freq_cours_eau", "strahler_max",
                               "rb_bifurc", "lcp_km", "pente_lcp")),
    ("Temps de concentration (estimés)", ("tc_kirpich_min", "tc_giandotti_h")),
)
COPERNICUS = ("© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the "
              "European Union and ESA; all rights reserved.")
STYLE = ("<style>body{font-family:Arial;font-size:9.5pt;color:#222}"
         "h1{font-size:18pt;color:#0b4a2c;margin-bottom:0}"
         "h2{font-size:12pt;color:#0b4a2c;margin-top:14px}"
         "td,th{border:1px solid #bbb;padding:3px 6px;font-size:8.5pt}"
         "th{background:#e6f0ea}.small{color:#555;font-size:8pt}</style>")


def _value(row, key):
    v = row.get(key)
    if isinstance(v, float) and abs(v) >= 1:
        v = round(v, 1 if abs(v) >= 100 else 2)
    return "-" if v is None else fmt(v)


def report_html(basin, row, maps, sub=None):
    """HTML du rapport. `maps` : chemins PNG des cartes, dans l'ordre d'affichage."""
    p = ["<html><head>", STYLE, "</head><body>",
         "<h1>{}</h1>".format(_h(_t("Rapport de bassin versant"))),
         '<p class="small">{} · {} · {}</p>'.format(_h(APP_NAME), basin.created.strftime("%d/%m/%Y %H:%M"), _h(AUTHOR))]
    p.append("<h2>{}</h2><table>".format(_h(_t("Chiffres clés"))))
    for i in range(0, len(KEY_FIGURES), 2):
        p.append("<tr>")
        for k in KEY_FIGURES[i:i + 2]:
            lab, unit, _, _ = FIELD_LABELS[k]
            p.append("<th align='left'>{}</th><td>{} {}</td>".format(_h(lab), _h(_value(row, k)), _h(unit)))
        p.append("</tr>")
    p.append("</table>")
    if basin.warnings:
        p.append("<h2>{}</h2><ul>{}</ul>".format(
            _h(_t("À vérifier")), "".join("<li>{}</li>".format(_h(w)) for w in basin.warnings)))
    for m in maps:
        p.append('<p><img src="{}" width="980"/></p>'.format(QUrl.fromLocalFile(m).toString()))
    for i, (title, keys) in enumerate(SECTIONS):
        p.append("<h2{}>{}</h2><table><tr><th>{}</th><th>{}</th><th>{}</th><th>{}</th></tr>".format(
            ' style="page-break-before:always"' if i == 0 else "", _h(_t(title)), _h(_t("Paramètre")), _h(_t("Valeur")), _h(_t("Unité")), _h(_t("Formule / méthode"))))
        for k in keys:
            lab, unit, _, formula = FIELD_LABELS[k]
            p.append("<tr><td>{}</td><td align='right'>{}</td><td>{}</td><td>{}</td></tr>".format(
                _h(lab), _h(_value(row, k)), _h(unit), _h(formula)))
        p.append("</table>")
    charts = [c for c in basin.charts if c.lower().endswith(".png") and os.path.exists(c)]
    for c in charts:
        p.append('<p><img src="{}" width="480"/></p>'.format(QUrl.fromLocalFile(c).toString()))
    if sub is not None:
        cols = ("id", "aire_km2", "z_moy", "pente_moy", "kc_gravelius", "dens_drain", "lcp_km")
        p.append("<h2>{}</h2><table><tr>".format(_h(_t("Sous-bassins versants"))))
        for k in cols:
            lab, unit, _, _ = FIELD_LABELS[k]
            p.append("<th>{}{}</th>".format(_h(lab), " ({})".format(_h(unit)) if unit else ""))
        p.append("</tr>")
        for r in sub:
            p.append("<tr>{}</tr>".format("".join("<td align='right'>{}</td>".format(_h(_value(r, k))) for k in cols)))
        p.append("</table>")
    p.append("<h2>{}</h2><table>".format(_h(_t("Données et paramètres de calcul"))))
    rows = [(_t("MNT"), os.path.basename(basin.dem_source or "")), (_t("Système de coordonnées"), basin.crs),
            (_t("Résolution"), basin.resolution)]
    rows += [(k, "{} {}".format(v if isinstance(v, str) else fmt(v), u).strip()) for k, v, u in basin.params]
    for k, v in rows:
        p.append("<tr><th align='left'>{}</th><td>{}</td></tr>".format(_h(k), _h(v)))
    p.append("</table>")
    p.append("<h2>{}</h2><p>{}</p>".format(_h(_t("Méthode")), _h(basin.method).replace("\n", "<br/>")))
    p.append("<h2>{}</h2><p>{}</p>".format(_h(_t("Limites")), _h(basin.limits).replace("\n", "<br/>")))
    source = " ".join([os.path.basename(basin.dem_source or "")] + [str(v) for _, v, _ in basin.params]).lower()
    if "copernicus" in source or "cop30" in source or "cop90" in source:
        p.append('<p class="small">{}</p>'.format(_h(COPERNICUS)))
    p.append("</body></html>")
    return "".join(p)


def write_report(basin, row, maps, path, sub=None):
    return write_pdf(report_html(basin, row, maps, sub), path)
