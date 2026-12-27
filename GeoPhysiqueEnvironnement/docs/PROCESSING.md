# Processing tools / Outils Traitements

In QGIS: **Processing Toolbox > TGS - TerraGeo Science**. The tools run in batch, in the model designer and with `qgis_process`.
Dans QGIS : **Boîte à outils Traitements > TGS - TerraGeo Science**. Les outils s'utilisent en lot, dans le modeleur et avec `qgis_process`.

| Identifier | English | Français |
|---|---|---|
| `tgs:oneclickwatershed` | Watershed of a point, DEM downloaded (Internet) | Bassin d'un point, MNT téléchargé (Internet) |
| `tgs:watershedsfromoutlets` | One basin per outlet point | Un bassin par exutoire |
| `tgs:automaticwatersheds` | Every basin above a minimum area | Tous les bassins au-dessus d'une superficie |
| `tgs:subbasins` | Sub-basins of an outlet, four methods | Sous-bassins d'un exutoire, quatre méthodes |
| `tgs:streamnetwork` | Streams (Strahler, Shreve), filled DEM, directions, accumulation | Réseau (Strahler, Shreve), MNT corrigé, directions, accumulation |
| `tgs:terrainindex` | TPI, TRI, VRM, relative position, TWI, SPI, LS, hypsometric integral, dissection | Mêmes indices, un par exécution |
| `tgs:curvature` | Seven curvatures | Sept courbures |
| `tgs:landforms` | Weiss, Wood, Dikau, slope position, ridges and valley lines | Weiss, Wood, Dikau, position sur le versant, crêtes et talwegs |

The DEM must be in a projected CRS in metres. Le MNT doit être dans un SCR projeté en mètres.

## Batch / Lot

Right-click a tool, **Execute as Batch Process**: for example one `terrainindex` row per DEM, or one row per index.
Clic droit sur un outil, **Exécuter comme processus de lot** : par exemple une ligne par MNT, ou une ligne par indice.

## Command line / Ligne de commande

```bash
qgis_process plugins enable GeoPhysiqueEnvironnement
qgis_process run tgs:oneclickwatershed --POINT="4.4161,44.3825 [EPSG:4326]" --RADIUS=300 --BASIN=basin.gpkg --DEM=dem.tif
```

`qgis_process help tgs:subbasins` lists every parameter. Tool and parameter names do not change with the language.
`qgis_process help tgs:subbasins` liste tous les paramètres. Les noms d'outils et de paramètres ne changent pas avec la langue.

## Attribute names / Noms des champs

Field names are short French words, kept stable so that models and scripts go on working. Les principaux :

| Field | Meaning | Unit |
|---|---|---|
| `aire_km2`, `perim_km` | area, perimeter | km², km |
| `z_min`, `z_max`, `z_moy`, `denivele_m` | minimum, maximum, mean elevation, relief | m |
| `pente_moy` | mean slope | degrees |
| `kc_gravelius`, `rf_forme`, `re_allong`, `rc_circul` | compactness, form factor, elongation, circularity | |
| `dens_drain`, `freq_cours_eau` | drainage density, stream frequency | km/km², 1/km² |
| `strahler_max`, `rb_bifurc` | highest order, bifurcation ratio | |
| `lcp_km`, `pente_lcp` | main channel length and slope | km, m/m |
| `tc_kirpich_min`, `tc_giandotti_h` | times of concentration (estimates) | min, h |
| `aval`, `amont` | downstream and upstream sub-basins | id |
| `touche_bord` | 1 = touches the DEM edge, probably incomplete | |

Formulas: [METHODES.md](METHODES.md).
