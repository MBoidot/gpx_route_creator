"""
Route Builder Module
- Construction du maillage de la route en relief
"""

import numpy as np
import trimesh
from shapely.geometry import LineString
from scipy.interpolate import RegularGridInterpolator
import math


def build_route_mesh(route_xy_mm, z_mm, x_mm, y_mm, route_width_mm, route_height_mm):
    """
    Construit un maillage pour la route en relief.
    
    Args:
        route_xy_mm: Coordonnées (x, y) de la route en mm
        z_mm: Tableau 2D des altitudes du terrain
        x_mm: Coordonnées x de la grille
        y_mm: Coordonnées y de la grille
        route_width_mm: Largeur de la route
        route_height_mm: Hauteur de la route
        
    Returns:
        trimesh.Trimesh: Maillage de la route
    """
    route_line = LineString(route_xy_mm)
    
    # Espacement entre les points de la route
    spacing = max(min(abs(x_mm[1] - x_mm[0]), abs(y_mm[1] - y_mm[0])) * 0.45, 0.15)
    count = max(2, int(math.ceil(route_line.length / spacing)) + 1)
    distances = np.linspace(0, route_line.length, count)
    pts = np.asarray([[route_line.interpolate(float(s)).x, route_line.interpolate(float(s)).y] for s in distances])
    
    # Interpolation des altitudes du terrain
    interp = RegularGridInterpolator(
        (y_mm[::-1], x_mm), z_mm[::-1, :],
        bounds_error=False, fill_value=None
    )
    zbase = interp(np.column_stack([pts[:, 1], pts[:, 0]]))
    zbase = np.maximum(zbase, 0.05)
    
    # Création des cylindres pour chaque segment de la route
    route_meshes = []
    for i in range(len(pts) - 1):
        p0 = np.array([pts[i, 0], pts[i, 1], zbase[i] + route_height_mm * 0.5])
        p1 = np.array([pts[i+1, 0], pts[i+1, 1], zbase[i+1] + route_height_mm * 0.5])
        vec = p1 - p0
        length = np.linalg.norm(vec)
        
        if length < 1e-5:
            continue
        
        cyl = trimesh.creation.cylinder(
            radius=route_width_mm / 2, 
            height=length, 
            sections=8
        )
        cyl.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec))
        cyl.apply_translation((p0 + p1) / 2)
        route_meshes.append(cyl)
    
    if route_meshes:
        return trimesh.util.concatenate(route_meshes)
    return None
