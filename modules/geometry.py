"""
Geometry Module
- Définition du rectangle englobant
- Calcul de l'échelle et des dimensions
- Création du système de coordonnées local
"""

import numpy as np
from pyproj import CRS
from shapely.geometry import LineString

MIN_GRID = 20  # fewest grid cells along any side


def local_metric_crs(lon, lat):
    """
    Crée un CRS métrique local (UTM) basé sur les coordonnées moyennes.
    
    Args:
        lon: Longitudes des points
        lat: Latitudes des points
        
    Returns:
        pyproj.CRS: Système de coordonnées UTM approprié
    """
    lon0 = float(np.mean(lon))
    lat0 = float(np.mean(lat))
    zone = int((lon0 + 180) // 6) + 1
    epsg = (32600 if lat0 >= 0 else 32700) + zone
    return CRS.from_epsg(epsg)


def compute_bounds(xy, margin_km, target_aspect):
    """
    Calcule les limites du rectangle englobant avec marge et ratio d'aspect.
    
    Args:
        xy: Coordonnées projetées (x, y) en mètres
        margin_km: Marge à ajouter autour de la trace en km
        target_aspect: Ratio largeur/hauteur souhaité
        
    Returns:
        tuple: (minx, miny, maxx, maxy) en mètres
    """
    line = LineString(xy)
    margin = margin_km * 1000.0
    minx, miny, maxx, maxy = line.bounds
    
    # Ajout de la marge
    minx -= margin
    miny -= margin
    maxx += margin
    maxy += margin
    
    # Ajustement pour respecter le ratio d'aspect
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    w, h = maxx - minx, maxy - miny
    
    if w / h < target_aspect:
        w = h * target_aspect
    else:
        h = w / target_aspect
    
    bounds = (cx - w/2, cy - h/2, cx + w/2, cy + h/2)
    return bounds


def compute_grid_dimensions(bounds, width_mm, height_mm, max_grid):
    """
    Calcule les dimensions de la grille en fonction des dimensions physiques.
    
    Args:
        bounds: Limites du rectangle (minx, miny, maxx, maxy)
        width_mm: Largeur physique du modèle en mm
        height_mm: Hauteur physique du modèle en mm
        max_grid: Nombre maximal de cellules le long du côté le plus long
        
    Returns:
        tuple: (cols, rows) - nombre de colonnes et lignes de la grille
    """
    longest = max(width_mm, height_mm)
    n_long = max(MIN_GRID, int(max_grid))

    if width_mm >= height_mm:
        cols = n_long
        rows = max(MIN_GRID, int(n_long * height_mm / width_mm))
    else:
        rows = n_long
        cols = max(MIN_GRID, int(n_long * width_mm / height_mm))
    
    return cols, rows
