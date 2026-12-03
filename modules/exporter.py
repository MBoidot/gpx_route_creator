"""
Exporter Module
- Export STL
- Export 3MF
- Vérification de l'étanchéité
"""

import trimesh
from pathlib import Path


def export_stl(mesh, output_path, **kwargs):
    """
    Exporte un maillage au format STL.
    
    Args:
        mesh: Maillage trimesh à exporter
        output_path: Chemin de sortie (avec ou sans extension .stl)
        **kwargs: Arguments supplémentaires pour mesh.export()
    """
    path = Path(output_path)
    if not path.suffix:
        path = path.with_suffix(".stl")
    
    mesh.export(str(path), **kwargs)
    return str(path.resolve())


def export_3mf(mesh, output_path, **kwargs):
    """
    Exporte un maillage au format 3MF.
    
    Args:
        mesh: Maillage trimesh à exporter
        output_path: Chemin de sortie (avec ou sans extension .3mf)
        **kwargs: Arguments supplémentaires
        
    Returns:
        str: Chemin du fichier exporté
    """
    path = Path(output_path)
    if not path.suffix:
        path = path.with_suffix(".3mf")
    
    # trimesh ne supporte pas directement le 3MF, on utilise py3mf ou on convertit via meshio
    try:
        import meshio
        meshio.write_points_cells(
            str(path),
            mesh.vertices,
            [("triangle", mesh.faces)],
            file_format="3mf"
        )
    except ImportError:
        try:
            # Alternative avec py3mf
            from py3mf import Model
            model = Model()
            model.add_mesh(mesh.vertices, mesh.faces)
            model.save(str(path))
        except ImportError:
            # Conversion via STL puis 3MF (nécessite un outil externe)
            stl_path = path.with_suffix(".stl")
            mesh.export(str(stl_path))
            print(f"3MF export requires meshio or py3mf. STL exported to {stl_path} instead.")
            return str(stl_path.resolve())
    
    return str(path.resolve())


def check_watertight(mesh):
    """
    Vérifie si un maillage est étanche.
    
    Args:
        mesh: Maillage trimesh
        
    Returns:
        tuple: (is_watertight, volume)
    """
    is_watertight = mesh.is_watertight
    volume = mesh.volume if is_watertight else 0.0
    return is_watertight, volume
