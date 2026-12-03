"""
Visualizer Module
- Visualisation 3D interactive avec pyvista
- Prévisualisation du terrain et de la route
"""

import numpy as np
import pyvista as pv


def visualize_3d(mesh, route_mesh=None, dem=None, x_mm=None, y_mm=None, 
                 route_xy_mm=None, show=True, screenshot_path=None):
    """
    Visualise le maillage 3D de manière interactive.
    
    Args:
        mesh: Maillage principal (terrain + socle)
        route_mesh: Maillage de la route (optionnel)
        dem: Tableau 2D des altitudes pour le fond (optionnel)
        x_mm: Coordonnées x de la grille (optionnel)
        y_mm: Coordonnées y de la grille (optionnel)
        route_xy_mm: Coordonnées de la route en 2D (optionnel)
        show: Afficher la fenêtre interactive
        screenshot_path: Chemin pour sauvegarder une capture d'écran
        
    Returns:
        pv.Plotter: Objet plotter pour une utilisation ultérieure
    """
    plotter = pv.Plotter()
    
    # Conversion du maillage trimesh en pyvista
    if isinstance(mesh, pv.PolyData):
        terrain = mesh
    else:
        # Supposons que mesh est un trimesh.Trimesh
        vertices = mesh.vertices
        faces = mesh.faces
        terrain = pv.PolyData(vertices, faces)
    
    # Ajout du terrain
    plotter.add_mesh(terrain, color="lightgreen", opacity=1.0, show_edges=False)
    
    # Ajout de la route si présente
    if route_mesh is not None:
        if isinstance(route_mesh, pv.PolyData):
            route = route_mesh
        else:
            vertices = route_mesh.vertices
            faces = route_mesh.faces
            route = pv.PolyData(vertices, faces)
        plotter.add_mesh(route, color="red", opacity=1.0, show_edges=False)
    
    # Ajout du fond (DEM) si présent
    if dem is not None and x_mm is not None and y_mm is not None:
        xx, yy = np.meshgrid(x_mm, y_mm)
        grid = pv.StructuredGrid(xx, yy, dem)
        plotter.add_mesh(
            grid,
            cmap="terrain",
            clim=[np.nanmin(dem), np.nanmax(dem)],
            opacity=0.3,
            show_scalar_bar=True
        )
    
    # Ajout de la trace de la route en 2D
    if route_xy_mm is not None:
        route_line = pv.PolyData(route_xy_mm)
        plotter.add_mesh(route_line, color="blue", line_width=3)
    
    # Configuration de la vue
    plotter.set_background("white")
    plotter.show_grid()
    
    # Capture d'écran si demandée
    if screenshot_path is not None:
        plotter.screenshot(screenshot_path)
    
    # Affichage
    if show:
        plotter.show()
    
    return plotter


def visualize_dem_2d(dem, x_mm, y_mm, route_xy_mm=None, show=True, screenshot_path=None):
    """
    Visualise le DEM en 2D avec matplotlib (alternative légère).
    
    Args:
        dem: Tableau 2D des altitudes
        x_mm: Coordonnées x de la grille
        y_mm: Coordonnées y de la grille
        route_xy_mm: Coordonnées de la route
        show: Afficher la fenêtre
        screenshot_path: Chemin pour sauvegarder la capture
        
    Returns:
        matplotlib.figure.Figure: Figure pour une utilisation ultérieure
    """
    import matplotlib.pyplot as plt
    
    fig, ax = plt.subplots(figsize=(10, 7))
    extent = (x_mm[0], x_mm[-1], y_mm[-1], y_mm[0])
    im = ax.imshow(dem, extent=extent, origin="upper", cmap="terrain")
    
    if route_xy_mm is not None:
        ax.plot(route_xy_mm[:, 0], route_xy_mm[:, 1], color="crimson", linewidth=1.2)
    
    ax.set_aspect("equal")
    ax.set_xlabel("mm")
    ax.set_ylabel("mm")
    fig.colorbar(im, ax=ax, label="Elevation")
    
    if screenshot_path is not None:
        fig.savefig(screenshot_path, dpi=180)
    
    if show:
        plt.show()
    
    return fig
