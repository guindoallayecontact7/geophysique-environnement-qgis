# -*- coding: utf-8 -*-
"""« Bassin en un clic » : du point cliqué au bassin complet, MNT téléchargé compris.

1. Repérage à 90 m : le bassin est délimité sur une fenêtre agrandie du seul côté
   où il touche le bord, jusqu'à ce qu'il soit entier.
2. Calcul à 30 m sur l'emprise trouvée (90 m si le bassin est trop grand).
3. Analyses habituelles de TGS : bassin, sous-bassins, ombrage.

Avec le MNT actif de l'utilisateur, seule l'étape 3 s'applique.
"""
import hashlib
import math
import os

import numpy as np
from osgeo import gdal, osr

from ..acquisition.catalogs import CATALOGS, SOURCE_BY_ID
from ..acquisition.http import redact, session
from ..acquisition.jobs import utm_epsg
from ..core import grid as G, hydrology as hy
from ..i18n import _t
from . import basins, topography
from .common import cells_to_km2, check_grid, ensure_hydro

COARSE_M, FINE_M = 90.0, 30.0
START_HALF_M = 30000.0      # demi-fenêtre de repérage
MAX_HALF_M = 300000.0       # au-delà, l'UTM se déforme et la mémoire manque
MAX_CELLS = 14000000        # vérifié : 13,4 M de cellules, environ 25 s
MARGIN_M = 2000.0
SNAP_M = 300.0
BIGGER_FACTOR = 3.0         # cours d'eau voisin signalé s'il draine 3 fois plus
SIDES = ("w", "s", "e", "n")


# --------------------------------------------------------------------------- géométrie
def to_utm(lon, lat):
    """Point WGS 84 → (epsg, x, y) dans son fuseau UTM."""
    if not -180 <= lon <= 180 or not -80 <= lat <= 84:
        raise ValueError(_t("Point hors de la zone couverte par l'UTM (latitudes de -80° à 84°)."))
    epsg = utm_epsg(lon, lat)
    x, y = _transform(4326, epsg, [(lon, lat)])[0]
    return epsg, x, y


def _transform(src, dst, pts):
    a, b = osr.SpatialReference(), osr.SpatialReference()
    a.ImportFromEPSG(src)
    b.ImportFromEPSG(dst)
    for s in (a, b):
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr = osr.CoordinateTransformation(a, b)
    return [tr.TransformPoint(float(x), float(y))[:2] for x, y in pts]


def bbox_wgs84(bounds, epsg, n=8):
    """Emprise géographique d'un rectangle UTM (bords densifiés)."""
    x0, y0, x1, y1 = bounds
    t = np.linspace(0, 1, n + 1)
    pts = [(x0 + (x1 - x0) * k, y) for k in t for y in (y0, y1)]
    pts += [(x, y0 + (y1 - y0) * k) for k in t for x in (x0, x1)]
    ll = _transform(epsg, 4326, pts)
    lon, lat = [p[0] for p in ll], [p[1] for p in ll]
    if max(lon) - min(lon) > 180:
        raise ValueError(_t("Zone à cheval sur le méridien 180° : utilisez votre propre MNT."))
    return [min(lon), min(lat), max(lon), max(lat)]


def grow(half, touched, factor=2.0, limit=MAX_HALF_M):
    """Agrandit les seuls côtés touchés. Renvoie (nouvelles distances, True si un côté a grandi)."""
    new = dict(half)
    for s in touched:
        new[s] = min(limit, half[s] * factor)
    return new, new != half


def touched_sides(mask):
    """Côtés de la grille atteints par le bassin (masque 2D, première ligne au nord)."""
    return [s for s, line in (("w", mask[:, 0]), ("s", mask[-1, :]), ("e", mask[:, -1]), ("n", mask[0, :]))
            if line.any()]


# --------------------------------------------------------------------------- MNT Copernicus
def fetch_dem(source_id, bounds, epsg, res, folder, fb):
    """Toutes les dalles Copernicus de l'emprise, assemblées et reprojetées. Le fichier est réutilisé."""
    key = "{}_{}_{}_{}".format(source_id, epsg, "_".join("{:.0f}".format(b) for b in bounds), res)
    name = "DEM_{}_{}.tif".format(source_id, hashlib.sha256(key.encode("ascii")).hexdigest()[:12])
    path = os.path.join(folder, name)
    if os.path.exists(path) and gdal.Open(path) is not None:
        return path
    os.makedirs(folder, exist_ok=True)
    src = SOURCE_BY_ID[source_id]
    aoi = {"bbox": bbox_wgs84(bounds, epsg)}
    failures = []
    for cat_id in ("pc", "es"):     # Planetary Computer, puis le miroir AWS
        fb.check()
        cat = CATALOGS[cat_id]
        try:
            scenes = cat.search(dict(src, catalog=cat_id), aoi, "", "", 100, 600, None, fb)
            if not scenes:
                failures.append(_t("{} : aucune dalle ici").format(cat.name))
                continue
            sess = session()
            urls = [cat.resolve(s, "data", None, sess)[0] for s in scenes]
            fb.info(_t("MNT Copernicus {} m : {} dalle(s) par {}…").format(int(res), len(urls), cat.name))
            _warp(urls, path, bounds, epsg, res, fb)
            return path
        except G.Canceled:
            raise
        except Exception as exc:  # noqa: BLE001 - on essaie le miroir avant d'abandonner
            fb.check()
            failures.append("{} : {}".format(cat.name, redact(exc)))
            fb.info("⚠ " + failures[-1])
    raise RuntimeError(_t("Téléchargement du MNT impossible. Vérifiez la connexion Internet, ou utilisez votre "
                          "propre MNT.") + " (" + " ; ".join(failures) + ")")


def _warp(urls, path, bounds, epsg, res, fb):
    options = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "4",
               "GDAL_HTTP_RETRY_DELAY": "2", "GDAL_HTTP_TIMEOUT": "60",
               "CPL_VSIL_CURL_CHUNK_SIZE": "1048576", "CPL_VSIL_CURL_CACHE_SIZE": "268435456"}
    before = {k: gdal.GetConfigOption(k) for k in options}
    tmp = path + ".tmp.tif"
    try:
        for k, v in options.items():
            gdal.SetConfigOption(k, v)
        # GeoTIFF seulement : le contenu d'un serveur ne choisit pas le pilote GDAL
        tiles = [gdal.OpenEx("/vsicurl/" + u, gdal.OF_RASTER, allowed_drivers=["GTiff"]) for u in urls]
        if any(t is None for t in tiles):
            raise RuntimeError(gdal.GetLastErrorMsg() or "gdal.OpenEx")
        ds = gdal.Warp(tmp, tiles, format="GTiff", dstSRS="EPSG:{}".format(epsg), outputBounds=tuple(bounds),
                       xRes=res, yRes=res, resampleAlg="bilinear", dstNodata=-9999, multithread=True,
                       warpMemoryLimit=512, outputType=gdal.GDT_Float32, callback=lambda *a: 0 if fb.is_canceled() else 1,
                       creationOptions=["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"])
        fb.check()
        if ds is None:
            raise RuntimeError(gdal.GetLastErrorMsg() or "gdal.Warp")
        ds = None
        os.replace(tmp, path)
    finally:
        for k, v in before.items():
            gdal.SetConfigOption(k, v)
        if os.path.exists(tmp):
            os.remove(tmp)


# --------------------------------------------------------------------------- repérage du bassin
def trace(ctx, path, band, x, y, radius_m, fill, fb):
    """Bassin de la cellule la plus drainée à moins de `radius_m` : (grille, masque 2D, cellule)."""
    grid = ctx.grid(path, band)
    r, c = grid.xy_to_rc(x, y)
    if not grid.inside(r, c) or not grid.valid[r, c]:
        raise ValueError(_t("Le point cliqué est hors du MNT ou en mer."))
    st = ensure_hydro(ctx, grid, fill, fb, (0, 100))
    r2, c2 = hy.snap_outlet(st.model, st.acc_d8, r, c, max(1, int(round(radius_m / grid.dx))), None)
    mask = (hy.label_basins(st.model, [r2 * grid.ncols + c2]) == 1).reshape(grid.z.shape)
    return grid, mask, (r2, c2)


def _bounds(x, y, half):
    snap = COARSE_M
    return [math.floor((x - half["w"]) / snap) * snap, math.floor((y - half["s"]) / snap) * snap,
            math.ceil((x + half["e"]) / snap) * snap, math.ceil((y + half["n"]) / snap) * snap]


def _cells(b, res):
    return (b[2] - b[0]) * (b[3] - b[1]) / (res * res)


def half_from_mask(grid, mask, x, y, margin):
    """Distances du point aux limites du bassin, avec une marge."""
    rows, cols = np.where(mask.any(axis=1))[0], np.where(mask.any(axis=0))[0]
    x0, y1 = grid.rc_to_xy(rows[0], cols[0])
    x1, y0 = grid.rc_to_xy(rows[-1], cols[-1])
    return {"w": max(0.0, x - float(x0)) + margin, "s": max(0.0, y - float(y0)) + margin,
            "e": max(0.0, float(x1) - x) + margin, "n": max(0.0, float(y1) - y) + margin}


def locate(ctx, x, y, epsg, radius_m, folder, fill, fb, fetch=fetch_dem):
    """MNT qui contient tout le bassin du point : (chemin, True si le bassin est entier)."""
    half = {s: START_HALF_M for s in SIDES}
    complete = False
    while True:
        fb.check()
        b = _bounds(x, y, half)
        coarse = fetch("cop90", b, epsg, COARSE_M, folder, fb)
        grid, mask, _ = trace(ctx, coarse, 1, x, y, radius_m, fill, fb)
        side = touched_sides(mask)
        if not side:
            complete = True
            break
        for factor in (2.0, 1.5, 1.25, 1.1):    # pas plus petit quand la limite de cellules approche
            half2, grown = grow(half, side, factor)
            if grown and _cells(_bounds(x, y, half2), COARSE_M) <= MAX_CELLS:
                break
        else:
            break
        half = half2
        fb.info(_t("Le bassin dépasse la zone : agrandissement et nouveau calcul…"))
    if not complete:
        return coarse, False
    half = half_from_mask(grid, mask, x, y, MARGIN_M)
    while _cells(_bounds(x, y, half), FINE_M) <= MAX_CELLS:
        fb.check()
        try:
            fine = fetch("cop30", _bounds(x, y, half), epsg, FINE_M, folder, fb)
            _, mask, _ = trace(ctx, fine, 1, x, y, radius_m, fill, fb)
        except (RuntimeError, ValueError, OSError) as exc:
            fb.info("⚠ " + _t("MNT à 30 m indisponible, calcul conservé à 90 m : {}").format(redact(exc)))
            return coarse, True
        side = touched_sides(mask)
        if not side:
            return fine, True
        half, grown = grow(half, side)
        if not grown:
            break
        fb.info(_t("Le bassin dépasse la zone : agrandissement et nouveau calcul…"))
    fb.info(_t("Bassin très étendu : calcul conservé à 90 m."))
    return coarse, True


def larger_stream(st, cell, radius_m):
    """Cours d'eau nettement plus gros à côté de l'exutoire retenu, ou None."""
    grid, (r, c) = st.grid, cell
    r2, c2 = hy.snap_outlet(st.model, st.acc_d8, r, c, max(2, int(round(2.5 * radius_m / grid.dx))), None)
    here, there = float(st.acc_d8[r, c]), float(st.acc_d8[r2, c2])
    if (r2, c2) == (r, c) or there < BIGGER_FACTOR * here:
        return None
    # l'aval immédiat de l'exutoire n'est pas un « autre » cours d'eau
    x, y = grid.rc_to_xy(r2, c2)
    return {"x": float(x), "y": float(y), "area_km2": cells_to_km2(there, grid),
            "distance_m": math.hypot((r2 - r) * grid.dy, (c2 - c) * grid.dx)}


# --------------------------------------------------------------------------- tâche complète
def run_one_click(params, ctx, fb):
    """params : lon, lat, ou x, y avec dem_path (MNT actif) ; snap_radius_m ; subbasins ; fill ;
    dem_folder (dossier des MNT téléchargés, réutilisés d'un appel à l'autre)."""
    p = dict({"snap_radius_m": SNAP_M, "subbasins": True, "band": 1, "fill": "fill", "dem_path": None}, **params)
    fill = {"fill": p["fill"], "max_depth": p.get("max_depth")}
    radius = float(p["snap_radius_m"])
    steps = [0.0]

    def sub(a, b):
        steps[0] = a
        return G.Feedback(lambda v: fb.progress(a + (b - a) * v / 100.0), fb.info, fb.is_canceled)

    complete = True
    if p["dem_path"]:
        path, x, y = p["dem_path"], float(p["x"]), float(p["y"])
        check_grid(ctx.grid(path, p["band"]))
    else:
        epsg, x, y = to_utm(float(p["lon"]), float(p["lat"]))
        folder = p.get("dem_folder") or os.path.join(ctx.workspace, "Acquisition", "one_click")
        path, complete = locate(ctx, x, y, epsg, radius, folder, fill, sub(0, 55))
    grid, mask, cell = trace(ctx, path, p["band"], x, y, radius, fill, sub(55, 60))
    n = int(mask.sum())
    if n < 30:
        raise ValueError(_t("Aucun cours d'eau à cet endroit : le bassin trouvé fait moins de 30 cellules. "
                            "Cliquez plus près d'une rivière ou augmentez la distance de recherche."))
    bigger = larger_stream(ctx.hydro, cell, radius)
    # réseau : seuil proportionnel au bassin, pour un dessin lisible quelle que soit sa taille
    common = dict(fill, dem_path=path, band=p["band"], threshold_cells=float(max(50, round(n / 400.0))))
    ox, oy = (float(v) for v in grid.rc_to_xy(*cell))
    basin = basins.run_outlets(dict(common, outlets=[(ox, oy, _t("Exutoire"))], snap=False), ctx, sub(60, 78))
    row = basin.extra["state"]["rows"][0]
    basin.add_param(_t("Point cliqué (X, Y)"), "{:.0f}, {:.0f}".format(x, y), "m")
    basin.add_param(_t("Recalage du point sur le cours d'eau"), math.hypot(ox - x, oy - y), "m")
    if not p["dem_path"]:
        basin.add_param(_t("Source du MNT"), "Copernicus DEM GLO-{:.0f}".format(grid.dx))
    if bigger:
        basin.warnings.append(_t("Un cours d'eau plus gros ({:.0f} km² drainés) passe à {:.0f} m de l'exutoire retenu. "
                                 "Si c'est lui que vous visiez, cliquez dessus.").format(
                                     bigger["area_km2"], bigger["distance_m"]))
    if not complete:
        basin.warnings.append(_t("Bassin plus grand que la limite de l'outil : le résultat est incomplet."))
    results = [basin]
    if p["subbasins"] and int(row["strahler_max"]) >= 2:
        fb.check()
        results.append(basins.run_subbasins({"method": "superficie", "min_area_km2": row["aire_km2"] / 15.0},
                                            ctx, sub(78, 92)))
    fb.check()
    results.insert(0, topography.run(dict(common, products=["hillshade"]), ctx, sub(92, 100)))
    return {"dem": path, "downloaded": not p["dem_path"], "results": results, "row": row, "outlet": (ox, oy),
            "bigger": bigger, "crs_wkt": grid.wkt, "complete": complete and not row["touche_bord"]}
