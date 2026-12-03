"""
Mesh Builder Module
- Génération du maillage 3D du terrain
- Création du socle
- Gestion des parois latérales
"""

import numpy as np
import trimesh


def make_mesh(z_mm, x_mm, y_mm, base_mm, sea_mask, sea_drop_mm, route_xy_mm=None,
              route_width_mm=1.2, route_height_mm=1.0):
    """
    Construit un maillage 3D fermé pour le terrain.
    
    Args:
        z_mm: Tableau 2D des altitudes en mm
        x_mm: Coordonnées x de la grille en mm
        y_mm: Coordonnées y de la grille en mm
        base_mm: Épaisseur du socle en mm
        sea_mask: Masque des zones maritimes
        sea_drop_mm: Abaissement de la surface maritime en mm
        route_xy_mm: Coordonnées de la route en mm (optionnel)
        route_width_mm: Largeur de la route en mm
        route_height_mm: Hauteur de la route en mm
        
    Returns:
        trimesh.Trimesh: Maillage 3D du terrain
    """
    rows, cols = z_mm.shape
    
    # Sommets de la surface
    xx, yy = np.meshgrid(x_mm, y_mm)
    top_z = z_mm.copy()
    top_z[sea_mask] -= sea_drop_mm
    verts_top = np.column_stack([xx.ravel(), yy.ravel(), top_z.ravel()])
    faces = []
    
    # Deux triangles par cellule de grille
    idx = np.arange(rows * cols).reshape(rows, cols)
    a, b = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel()
    c, d = idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
    faces.extend(np.column_stack([a, d, b]).tolist())
    faces.extend(np.column_stack([a, c, d]).tolist())
    
    # Sommets du bas à z=0
    verts_bottom = np.column_stack([xx.ravel(), yy.ravel(), np.zeros(rows * cols)])
    n = rows * cols
    all_verts = np.vstack([verts_top, verts_bottom])
    
    # Faces du bas (sens inverse)
    faces.extend(np.column_stack([n + a, n + b, n + d]).tolist())
    faces.extend(np.column_stack([n + a, n + d, n + c]).tolist())
    
    # Parois latérales
    perimeter = []
    perimeter.extend(idx[0, :].tolist())
    perimeter.extend(idx[1:, -1].tolist())
    perimeter.extend(idx[-1, -2::-1].tolist())
    perimeter.extend(idx[-2:0:-1, 0].tolist())
    
    for i, v0 in enumerate(perimeter):
        v1 = perimeter[(i + 1) % len(perimeter)]
        faces.append([v0, v1, n + v1])
        faces.append([v0, n + v1, n + v0])
    
    mesh = trimesh.Trimesh(vertices=all_verts, faces=np.asarray(faces), process=True)
    
    # Ajout de la route si spécifiée
    if route_xy_mm is not None and len(route_xy_mm) >= 2 and route_width_mm > 0 and route_height_mm > 0:
        route_mesh = build_route_mesh(
            route_xy_mm, z_mm, x_mm, y_mm, 
            route_width_mm, route_height_mm
        )
        if route_mesh is not None:
            mesh = trimesh.util.concatenate([mesh, route_mesh])
    
    return mesh


def build_route_mesh(route_xy_mm, z_mm, x_mm, y_mm, route_width_mm, route_height_mm):
    """
    Construit un maillage pour la route en forme de demi-tube.
    
    Args:
        route_xy_mm: Coordonnées (x, y) de la route en mm
        z_mm: Tableau 2D des altitudes du terrain
        x_mm: Coordonnées x de la grille
        y_mm: Coordonnées y de la grille
        route_width_mm: Largeur de la route (diamètre du tube)
        route_height_mm: Hauteur de la route (hauteur du demi-tube)
        
    Returns:
        trimesh.Trimesh: Maillage de la route en demi-tube
    """
    from shapely.geometry import LineString
    from scipy.interpolate import RegularGridInterpolator
    import math
    
    route_line = LineString(route_xy_mm)
    
    # Espacement entre les points de la route
    spacing = max(min(abs(x_mm[1] - x_mm[0]), abs(y_mm[1] - y_mm[0])) * 0.45, 0.15)
    count = max(2, int(math.ceil(route_line.length / spacing)) + 1)
    distances = np.linspace(0, route_line.length, count)
    pts = np.asarray([[route_line.interpolate(float(s)).x, route_line.interpolate(float(s)).y] for s in distances])
    
    # Interpolation des altitudes du terrain
    interp = RegularGridInterpolator(
        (y_mm, x_mm), z_mm,
        bounds_error=False, fill_value=None
    )
    zbase = interp(np.column_stack([pts[:, 1], pts[:, 0]]))
    zbase = np.maximum(zbase, 0.05)
    
    # Paramètres du demi-tube
    radius = route_width_mm / 2
    num_segments = len(pts) - 1
    num_circle_points = 16
    
    # Génération des vertices et faces pour le demi-tube
    vertices = []
    faces = []
    
    # Pour chaque point de la route
    for i in range(len(pts)):
        x, y = pts[i, 0], pts[i, 1]
        z = zbase[i] + route_height_mm
        
        # Direction de la route
        if i == 0:
            if num_segments > 0:
                dx = pts[i+1, 0] - pts[i, 0]
                dy = pts[i+1, 1] - pts[i, 1]
            else:
                dx, dy = 1, 0
        elif i == len(pts) - 1:
            dx = pts[i, 0] - pts[i-1, 0]
            dy = pts[i, 1] - pts[i-1, 1]
        else:
            dx = (pts[i+1, 0] - pts[i-1, 0]) / 2
            dy = (pts[i+1, 1] - pts[i-1, 1]) / 2
        
        # Normaliser
        length = math.sqrt(dx*dx + dy*dy)
        if length > 1e-10:
            dx, dy = dx/length, dy/length
        
        # Vecteurs perpendiculaires
        perp_x1, perp_y1 = -dy, dx
        perp_x2, perp_y2 = dy, -dx
        
        # Points du demi-cercle
        for j in range(num_circle_points):
            angle = -math.pi/2 + (j / (num_circle_points - 1)) * math.pi
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            
            offset_x = radius * (cos_a * perp_x1 + sin_a * perp_x2)
            offset_y = radius * (cos_a * perp_y1 + sin_a * perp_y2)
            offset_z = -radius * math.sin(angle)
            
            vertices.append([x + offset_x, y + offset_y, z + offset_z])
    
    # Faces
    for i in range(num_segments):
        base_idx = i * num_circle_points
        next_base_idx = (i + 1) * num_circle_points
        
        for j in range(num_circle_points - 1):
            v0 = base_idx + j
            v1 = base_idx + j + 1
            v2 = next_base_idx + j
            v3 = next_base_idx + j + 1
            
            faces.append([v0, v1, v2])
            faces.append([v1, v3, v2])
    
    # Fermeture des extrémités (end caps)
    # With downward-facing tube, the caps should be at the top (highest z points)
    # The first and last circle points have the highest z values (at angle -pi/2 and pi/2)
    if num_segments > 0:
        # First end cap: connect all points to the center top point (index 0)
        for j in range(num_circle_points - 1):
            faces.append([0, j + 1, j])
        
        # Last end cap: connect all points to the center top point
        last_base = num_segments * num_circle_points
        for j in range(num_circle_points - 1):
            faces.append([last_base, last_base + j, last_base + j + 1])
    
    if vertices:
        return trimesh.Trimesh(vertices=np.array(vertices), faces=np.array(faces), process=True)
    return None
