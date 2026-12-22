"""
Mesh Builder Module
- Génération du maillage 3D du terrain
- Création du socle
- Gestion des parois latérales
"""

import numpy as np
import trimesh


MODEL_SHAPES = ("rect", "round")
SHELL_MODES = ("solid", "hollow")
ROUTE_MODES = ("raised", "cut")
MIN_FLOOR_MM = 0.4  # lowest cavity ceiling, so the cavity never touches z=0


def make_terrain_mesh(xx, yy, zz):
    """
    Construit un solide fermé à partir d'une grille structurée de points de surface.

    La grille (rows, cols) peut être déformée (par ex. disque, voir disc_grid)
    tant que son contour reste orienté dans le sens trigonométrique vu de dessus.
    Le dessous est plat à z=0.

    Args:
        xx, yy: Coordonnées x, y des points de surface (rows, cols) en mm
        zz: Altitudes des points de surface (rows, cols) en mm

    Returns:
        trimesh.Trimesh: Solide fermé, normales sortantes
    """
    rows, cols = zz.shape
    n = rows * cols
    top = np.column_stack([xx.ravel(), yy.ravel(), zz.ravel()])
    bottom = top.copy()
    bottom[:, 2] = 0.0

    idx = np.arange(n).reshape(rows, cols)
    a, b = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel()
    c, d = idx[1:, :-1].ravel(), idx[1:, 1:].ravel()

    perimeter = np.concatenate([
        idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]
    ])
    v0, v1 = perimeter, np.roll(perimeter, -1)

    faces = np.vstack([
        np.column_stack([a, b, d]), np.column_stack([a, d, c]),                  # dessus
        n + np.column_stack([a, d, b]), n + np.column_stack([a, c, d]),          # dessous
        np.column_stack([n + v0, n + v1, v1]), np.column_stack([n + v0, v1, v0]),  # parois
    ])
    return trimesh.Trimesh(vertices=np.vstack([top, bottom]), faces=faces, process=True)


def _grid_topology(rows, cols):
    """Top-surface triangles (CCW seen from above) and CCW perimeter of a grid."""
    idx = np.arange(rows * cols).reshape(rows, cols)
    a, b = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel()
    c, d = idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
    top = np.vstack([np.column_stack([a, b, d]), np.column_stack([a, d, c])])
    perimeter = np.concatenate([
        idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]
    ])
    return top, perimeter


def make_shell_mesh(outer, inner):
    """
    Coque ouverte par le dessous : solide fermé entre la surface du terrain et
    le plafond d'une cavité, reliés par une couronne plate à z=0.

    Args:
        outer: (xx, yy, zz) de la surface extérieure, grilles (rows, cols)
        inner: (xx, yy, zz) du plafond de la cavité, même forme ; son contour
            doit être à l'intérieur de celui de `outer` (même sens trigonométrique)

    Returns:
        trimesh.Trimesh: Solide fermé, normales sortantes
    """
    rows, cols = outer[2].shape
    n = rows * cols
    top, per = _grid_topology(rows, cols)
    p = len(per)
    vertices = np.vstack([
        np.column_stack([g.ravel() for g in outer]),
        np.column_stack([g.ravel() for g in inner]),
        np.column_stack([outer[0].ravel()[per], outer[1].ravel()[per], np.zeros(p)]),
        np.column_stack([inner[0].ravel()[per], inner[1].ravel()[per], np.zeros(p)]),
    ])
    k = np.arange(p)
    k1 = (k + 1) % p
    ob, ib = 2 * n + k, 2 * n + p + k
    ob1, ib1 = 2 * n + k1, 2 * n + p + k1
    faces = np.vstack([
        top,                                                                   # dessus
        n + top[:, ::-1],                                                      # plafond de la cavité
        np.column_stack([ob, ob1, per[k1]]), np.column_stack([ob, per[k1], per]),             # paroi extérieure
        np.column_stack([ib, n + per[k1], ib1]), np.column_stack([ib, n + per, n + per[k1]]),  # paroi intérieure
        np.column_stack([ob, ib1, ob1]), np.column_stack([ob, ib, ib1]),       # couronne du dessous
    ])
    return trimesh.Trimesh(vertices=vertices, faces=faces, process=True)


def offset_below(z, dx, dy, thickness):
    """
    Surface située à `thickness` sous la surface z (érosion par une boule) :
    l'épaisseur reste constante perpendiculairement aux pentes.

    Args:
        z: Altitudes (rows, cols) en mm sur une grille régulière
        dx, dy: Pas de la grille en mm (colonnes, lignes)
        thickness: Épaisseur en mm
    """
    rows, cols = z.shape
    ki, kj = int(thickness // dy), int(thickness // dx)
    padded = np.pad(z, ((ki, ki), (kj, kj)), mode='edge')
    out = z - thickness
    for di in range(-ki, ki + 1):
        for dj in range(-kj, kj + 1):
            d2 = (di * dy) ** 2 + (dj * dx) ** 2
            if d2 >= thickness ** 2:
                continue
            shifted = padded[ki + di:ki + di + rows, kj + dj:kj + dj + cols]
            np.minimum(out, shifted - np.sqrt(thickness ** 2 - d2), out=out)
    return out


def corridor_polygons(route_xy_mm, width_mm, join_segments=8):
    """
    Couloir de largeur width_mm autour du tracé, sous forme de polygones
    trigonométriques qui se chevauchent : un quadrilatère par segment et un
    polygone régulier par sommet (jonctions arrondies). Leur union est le couloir.
    """
    r = width_mm / 2
    pts = np.asarray(route_xy_mm, dtype=float)
    polys = []
    for p0, p1 in zip(pts[:-1], pts[1:]):
        t = p1 - p0
        length = np.hypot(*t)
        if length < 1e-9:
            continue
        n = np.array([-t[1], t[0]]) * (r / length)
        polys.append(np.array([p0 - n, p1 - n, p1 + n, p0 + n]))
    a = np.linspace(0, 2 * np.pi, join_segments, endpoint=False)
    circle = r * np.column_stack([np.cos(a), np.sin(a)])
    polys.extend(p + circle for p in pts)
    return polys


def cut_route(mesh, route_xy_mm, width_mm):
    """
    Fente verticale sur toute la hauteur du solide le long du tracé
    (différence booléenne avec manifold3d). Le résultat reste un solide fermé.
    """
    import manifold3d as mf

    z0, z1 = mesh.bounds[:, 2]
    cutter = mf.Manifold.extrude(mf.CrossSection(corridor_polygons(route_xy_mm, width_mm)), z1 - z0 + 2)
    cutter = cutter.translate((0, 0, z0 - 1))
    solid = mf.Manifold(mf.Mesh(vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
                                tri_verts=np.asarray(mesh.faces, dtype=np.uint32)))
    out = (solid - cutter).to_mesh()
    return trimesh.Trimesh(np.asarray(out.vert_properties)[:, :3], np.asarray(out.tri_verts), process=False)


def near_polyline(route_xy_mm, xx, yy, dist_mm):
    """Masque des points (xx, yy) à moins de dist_mm du tracé."""
    from scipy.spatial import cKDTree
    from shapely.geometry import LineString

    line = LineString(route_xy_mm)
    count = max(2, int(np.ceil(line.length / (dist_mm / 8))) + 1)
    pts = np.array([line.interpolate(float(s)).coords[0] for s in np.linspace(0, line.length, count)])
    dist, _ = cKDTree(pts).query(np.column_stack([xx.ravel(), yy.ravel()]), distance_upper_bound=dist_mm)
    return np.isfinite(dist).reshape(xx.shape)


def pillar_positions(allowed, x_mm, y_mm, spacing_mm):
    """
    Centres des piliers : points d'un réseau de pas spacing_mm tombant dans les
    cellules autorisées, plus un pilier par zone autorisée connexe que le réseau
    manque (chaque îlot découpé par le tracé repose ainsi sur au moins un pilier).

    Args:
        allowed: Masque (rows, cols) des centres de pilier possibles
        x_mm, y_mm: Coordonnées des colonnes et des lignes en mm
        spacing_mm: Pas du réseau (0 = un seul pilier par zone)

    Returns:
        np.ndarray (N, 2) des centres en mm
    """
    from scipy import ndimage

    labels, count = ndimage.label(allowed)
    dx, dy = x_mm[1] - x_mm[0], y_mm[1] - y_mm[0]
    picks, covered = [], set()
    if spacing_mm > 0:
        for y in np.arange(y_mm[0] + spacing_mm / 2, y_mm[-1], spacing_mm):
            for x in np.arange(x_mm[0] + spacing_mm / 2, x_mm[-1], spacing_mm):
                j, i = int(round((y - y_mm[0]) / dy)), int(round((x - x_mm[0]) / dx))
                if labels[j, i]:
                    picks.append((x_mm[i], y_mm[j]))
                    covered.add(labels[j, i])
    for label, box in enumerate(ndimage.find_objects(labels), start=1):
        if label in covered or box is None:
            continue
        jj, ii = np.nonzero(labels[box] == label)
        jj, ii = jj + box[0].start, ii + box[1].start
        k = np.argmin((jj - jj.mean()) ** 2 + (ii - ii.mean()) ** 2)  # cellule la plus proche du centre de la zone
        picks.append((x_mm[ii[k]], y_mm[jj[k]]))
    return np.array(picks).reshape(-1, 2)


def make_pillars_mesh(centers, radius, top_at, segments=16):
    """
    Piliers cylindriques de z=0 jusqu'à top_at(x, y) (hauteur du dessus de chaque pilier).

    Returns:
        trimesh.Trimesh ou None s'il n'y a aucun pilier
    """
    pillars = []
    for x, y in centers:
        top = top_at(x, y)
        cyl = trimesh.creation.cylinder(radius=radius, height=top, sections=segments)
        cyl.apply_translation((x, y, top / 2))
        pillars.append(cyl)
    return trimesh.util.concatenate(pillars) if pillars else None


def disc_grid(n, radius, cx, cy):
    """
    Grille n x n déformée en disque (projection elliptique carré -> cercle).

    Le bord du carré devient le cercle de rayon `radius` centré en (cx, cy).
    """
    u, v = np.meshgrid(np.linspace(-1, 1, n), np.linspace(-1, 1, n))
    xx = u * np.sqrt(1 - v ** 2 / 2)
    yy = v * np.sqrt(1 - u ** 2 / 2)
    return cx + radius * xx, cy + radius * yy


def rect_loop(x0, y0, x1, y1):
    """Contour rectangulaire, sens trigonométrique."""
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=float)


def circle_loop(cx, cy, r, segments=256):
    """Contour circulaire, sens trigonométrique."""
    t = np.linspace(0, 2 * np.pi, segments, endpoint=False)
    return np.column_stack([cx + r * np.cos(t), cy + r * np.sin(t)])


def make_frame_mesh(outer, inner, z_top):
    """
    Cadre : solide fermé entre deux contours correspondants, de z=0 à z_top.

    Args:
        outer: Contour extérieur (K, 2), sens trigonométrique
        inner: Contour intérieur (K, 2), même nombre de points, même sens
        z_top: Hauteur du dessus du cadre en mm

    Returns:
        trimesh.Trimesh: Solide fermé, normales sortantes
    """
    k = len(outer)
    def layer(loop, z):
        return np.column_stack([loop, np.full(k, z)])
    vertices = np.vstack([layer(outer, 0), layer(outer, z_top), layer(inner, 0), layer(inner, z_top)])

    i = np.arange(k)
    j = (i + 1) % k
    ob, ot, ib, it = 0, k, 2 * k, 3 * k
    faces = np.vstack([
        np.column_stack([ob + i, ob + j, ot + j]), np.column_stack([ob + i, ot + j, ot + i]),  # extérieur
        np.column_stack([ib + i, it + j, ib + j]), np.column_stack([ib + i, it + i, it + j]),  # intérieur
        np.column_stack([ot + i, ot + j, it + j]), np.column_stack([ot + i, it + j, it + i]),  # dessus
        np.column_stack([ob + i, ib + j, ob + j]), np.column_stack([ob + i, ib + i, ib + j]),  # dessous
    ])
    return trimesh.Trimesh(vertices=vertices, faces=faces, process=True)


def make_mesh(z_mm, x_mm, y_mm, base_mm, sea_mask, sea_drop_mm, route_xy_mm=None,
              route_width_mm=1.2, route_height_mm=1.0, route_profile="round"):
    """
    Construit un maillage 3D fermé pour un terrain rectangulaire.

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
    xx, yy = np.meshgrid(x_mm, y_mm)
    top_z = z_mm.copy()
    top_z[sea_mask] -= sea_drop_mm
    mesh = make_terrain_mesh(xx, yy, top_z)

    if route_xy_mm is not None and len(route_xy_mm) >= 2 and route_width_mm > 0 and route_height_mm > 0:
        route_mesh = build_route_mesh(
            route_xy_mm, z_mm, x_mm, y_mm,
            route_width_mm, route_height_mm, route_profile
        )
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
