"""
Mesh Builder Module
- Génération du maillage 3D du terrain
- Création du socle
- Gestion des parois latérales
"""

import numpy as np
import trimesh


def make_mesh(z_mm, x_mm, y_mm, base_mm, sea_mask, sea_drop_mm, route_xy_mm=None,
              route_width_mm=1.2, route_height_mm=1.0, route_profile="round"):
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
        route_profile: "round" ou "rect" (voir build_route_mesh)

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
            route_width_mm, route_height_mm, route_profile
        )
        if route_mesh is not None:
            mesh = trimesh.util.concatenate([mesh, route_mesh])
    
    return mesh


ROUTE_PROFILES = ("round", "rect")


def build_route_mesh(route_xy_mm, z_mm, x_mm, y_mm, route_width_mm, route_height_mm,
                     route_profile="round", circle_segments=16):
    """
    Construit la route comme un solide fermé balayé le long du tracé.

    Le profil (cercle ou rectangle) est centré sur la surface du terrain :
    moitié au-dessus, moitié en dessous. Les extrémités sont fermées, donc
    la route est un solide étanche indépendant ; la fusion avec le terrain
    est laissée au slicer.

    Args:
        route_xy_mm: Coordonnées (x, y) de la route en mm
        z_mm: Tableau 2D des altitudes du terrain
        x_mm: Coordonnées x de la grille
        y_mm: Coordonnées y de la grille
        route_width_mm: Diamètre ("round") ou largeur ("rect") en mm
        route_height_mm: Hauteur du rectangle en mm (ignorée pour "round")
        route_profile: "round" (cylindre) ou "rect" (pavé)
        circle_segments: Nombre de côtés du cercle

    Returns:
        trimesh.Trimesh: Maillage fermé de la route
    """
    from shapely.geometry import LineString
    from scipy.interpolate import RegularGridInterpolator

    if route_profile not in ROUTE_PROFILES:
        raise ValueError(f"route_profile must be one of {ROUTE_PROFILES}")

    # Rééchantillonnage régulier, plus fin que la grille du terrain
    line = LineString(route_xy_mm)
    spacing = max(min(abs(x_mm[1] - x_mm[0]), abs(y_mm[1] - y_mm[0])) * 0.45, 0.15)
    count = max(2, int(np.ceil(line.length / spacing)) + 1)
    pts = np.array([line.interpolate(float(s)).coords[0]
                    for s in np.linspace(0, line.length, count)])

    interp = RegularGridInterpolator((y_mm, x_mm), z_mm, bounds_error=False, fill_value=None)
    zc = interp(pts[:, ::-1])

    # Profil 2D (u = horizontal perpendiculaire au tracé, v = vertical), sens trigonométrique
    if route_profile == "round":
        r = route_width_mm / 2
        theta = np.linspace(0, 2 * np.pi, circle_segments, endpoint=False)
        profile = np.column_stack([r * np.cos(theta), r * np.sin(theta)])
        half_h = r
    else:
        w, h = route_width_mm / 2, route_height_mm / 2
        profile = np.array([[w, -h], [w, h], [-w, h], [-w, -h]])
        half_h = h

    # Le dessous de la route ne doit pas passer sous le plateau (z=0)
    zc = np.maximum(zc, half_h)

    # Tangente horizontale (différences centrées) et perpendiculaire à gauche
    tangent = np.gradient(pts, axis=0)
    norm = np.linalg.norm(tangent, axis=1, keepdims=True)
    tangent = np.divide(tangent, norm, out=np.tile([1.0, 0.0], (len(pts), 1)), where=norm > 1e-12)
    perp = np.column_stack([-tangent[:, 1], tangent[:, 0]])

    n, k = len(pts), len(profile)
    ring = np.empty((n, k, 3))
    ring[:, :, :2] = pts[:, None, :] + profile[None, :, 0, None] * perp[:, None, :]
    ring[:, :, 2] = zc[:, None] + profile[None, :, 1]
    vertices = np.vstack([ring.reshape(-1, 3),
                          [[*pts[0], zc[0]], [*pts[-1], zc[-1]]]])

    # (perp, z, tangente) forme un repère direct : avec un profil trigonométrique,
    # (a, b, c) donne des normales sortantes
    i = np.arange(n - 1)[:, None]
    j = np.arange(k)[None, :]
    a = i * k + j
    b = i * k + (j + 1) % k
    c = a + k
    d = b + k
    sides = np.concatenate([np.stack([a, b, c], -1).reshape(-1, 3),
                            np.stack([b, d, c], -1).reshape(-1, 3)])

    start_c, end_c = n * k, n * k + 1
    j = np.arange(k)
    jn = (j + 1) % k
    last = (n - 1) * k
    caps = np.concatenate([
        np.column_stack([np.full(k, start_c), jn, j]),
        np.column_stack([np.full(k, end_c), last + j, last + jn]),
    ])

    return trimesh.Trimesh(vertices=vertices, faces=np.vstack([sides, caps]), process=True)
