"""
GPX Import Module
- Lecture et nettoyage des parcours GPX
- Projection en coordonnées métriques locales
- Rééchantillonnage des points
"""

import numpy as np
import gpxpy
from shapely.geometry import LineString
import math


def load_gpx(path):
    """
    Charge un fichier GPX et extrait les points de la trace.
    Nettoie les doublons consécutifs.
    
    Args:
        path: Chemin vers le fichier GPX
        
    Returns:
        np.ndarray: Tableau de points (longitude, latitude)
    """
    with open(path, "r", encoding="utf-8") as f:
        gpx = gpxpy.parse(f)
    
    pts = []
    for track in gpx.tracks:
        for seg in track.segments:
            pts.extend((pt.longitude, pt.latitude) for pt in seg.points)
    
    if not pts:
        for route in gpx.routes:
            pts.extend((pt.longitude, pt.latitude) for pt in route.points)
    
    if not pts:
        raise ValueError("No track/route points found in GPX.")
    
    # Suppression des doublons consécutifs
    clean = [pts[0]]
    for pt in pts[1:]:
        if pt != clean[-1]:
            clean.append(pt)
    
    if len(clean) < 2:
        raise ValueError("GPX must contain at least two distinct points.")
    
    return np.asarray(clean, dtype=float)


def project_track(lonlat, target_crs):
    """
    Projette les coordonnées GPX dans un système métrique local.
    
    Args:
        lonlat: Tableau de points (longitude, latitude)
        target_crs: Système de coordonnées cible (ex: EPSG:32631 pour UTM zone 31N)
        
    Returns:
        np.ndarray: Coordonnées projetées (x, y) en mètres
    """
    from pyproj import Transformer
    transformer = Transformer.from_crs("EPSG:4326", target_crs, always_xy=True)
    x, y = transformer.transform(lonlat[:, 0], lonlat[:, 1])
    return np.column_stack([x, y])


def smooth_line(coords, sigma_m):
    """
    Lisse une ligne par un filtre gaussien le long de la ligne (écart type sigma_m
    en mètres) : supprime le bruit GPS et arrondit les virages. Les extrémités
    restent en place. sigma_m <= 0 renvoie la ligne inchangée.
    """
    from scipy.ndimage import gaussian_filter1d

    if sigma_m <= 0 or len(coords) < 3:
        return np.asarray(coords)
    pts = resample_line(coords, max(sigma_m / 4, 1.0))
    smooth = gaussian_filter1d(pts, sigma=sigma_m / max(sigma_m / 4, 1.0), axis=0, mode='nearest')
    smooth[0], smooth[-1] = pts[0], pts[-1]
    return smooth


def resample_line(coords, step_m):
    """
    Rééchantillonne une ligne pour avoir des points espacés régulièrement.
    
    Args:
        coords: Tableau de coordonnées (x, y)
        step_m: Distance entre les points en mètres
        
    Returns:
        np.ndarray: Nouveaux points rééchantillonnés
    """
    line = LineString(coords)
    n = max(2, int(math.ceil(line.length / max(step_m, 1.0))) + 1)
    ds = np.linspace(0, line.length, n)
    return np.asarray([[line.interpolate(float(d)).x, line.interpolate(float(d)).y] for d in ds])
