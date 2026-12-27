# TGS - TerraGeo Science

**Click a river, get its watershed.** A QGIS plugin for watershed, terrain and landform analysis.

[Français](#français) · [Methods](GeoPhysiqueEnvironnement/docs/METHODES.md) · [Issues](https://github.com/guindoallayecontact7/geophysique-environnement-qgis/issues)

![One-click watershed of the Ardèche river at Pont d'Arc, France](images/one_click_watershed.png)

## What it does

One click on a river, and TGS:

1. downloads the Copernicus 30 m DEM (no account needed), with every tile required;
2. enlarges the area until the whole basin fits;
3. delineates the basin and its sub-basins;
4. computes about 30 morphometric parameters (Gravelius, Horton, Schumm, Melton, drainage density, times of concentration...);
5. writes a PDF report with maps, formulas, method and limits.

![Pages of the PDF report](images/watershed_report.png)

The other pages cover slope, aspect, hillshade, contours, hypsometry, curvatures, TPI, TRI, VRM, TWI, SPI, LS, landforms (Weiss, Wood), D8 / MFD / D-Infinity routing, Strahler and Shreve orders, profiles, A4 maps, statistics, and the download of DEMs, Landsat, Sentinel and ALOS PALSAR images. The interface and reports are in English and French.

## Processing tools

Eight tools are in the QGIS Processing Toolbox: one-click watershed, watersheds from outlets, automatic watersheds, sub-basins, stream network, terrain index, curvature and landforms. They run in batch, in models and with `qgis_process`: [list, fields and examples](GeoPhysiqueEnvironnement/docs/PROCESSING.md).

## Install

In QGIS (3.34 or later): **Plugins > Manage and Install Plugins**, search for **TGS**. Or download the zip from [Releases](https://github.com/guindoallayecontact7/geophysique-environnement-qgis/releases) and use **Install from ZIP**. QGIS 4 is declared compatible but has not been tested.

## First result in one minute

Open the TGS panel and press **Try the Wegnia example (Mali)**. It works without Internet. Then add a basemap, press **CLICK A RIVER ON THE MAP** and click any river.

## Check of the results

From the outlet of the Wegnia basin (Mali), the one-click tool finds 1,149.6 km², against 1,149.08 km² for the reference basin of the author's thesis, which was also derived from the Copernicus DEM. This is one basin and one DEM source: check your own results before any scientific interpretation. If you have a basin with a known area, please [open an issue](https://github.com/guindoallayecontact7/geophysique-environnement-qgis/issues) with the outlet coordinates and the area.

## Français

**Cliquez sur une rivière, obtenez son bassin versant.** TGS télécharge le MNT Copernicus 30 m sans compte, agrandit la zone jusqu'à contenir tout le bassin, délimite le bassin et ses sous-bassins, calcule environ 30 paramètres morphométriques et écrit un rapport PDF avec cartes, formules, méthode et limites.

Installation : **Extensions > Installer/Gérer les extensions**, chercher **TGS**. Pour un premier essai sans Internet, ouvrez le panneau et cliquez sur **Essayer avec l'exemple de Wegnia (Mali)**. L'interface suit la langue de QGIS ; elle se change aussi sur la page d'accueil. Huit outils sont aussi dans la boîte Traitements, pour le lot, les modèles et la ligne de commande ([liste et exemples](GeoPhysiqueEnvironnement/docs/PROCESSING.md)). Détails : [README de l'extension](GeoPhysiqueEnvironnement/README.md), [méthodes](GeoPhysiqueEnvironnement/docs/METHODES.md), [acquisition de données](GeoPhysiqueEnvironnement/docs/ACQUISITION.md).

Anciennement GeoPhysique & Environnement ; le dossier technique `GeoPhysiqueEnvironnement` est conservé.

## Development

`python empaqueter.py` builds the zip in `dist/`. Tests are in `GeoPhysiqueEnvironnement/tests/`. The source language is French; after adding a text, wrap it in `_t(...)` and add its English version to `i18n_en.json` (a test checks that none is missing).

## Licence

GPL-2.0 ou ultérieure, voir [LICENSE](LICENSE).
