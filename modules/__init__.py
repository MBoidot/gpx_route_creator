# Modules for GPX to 3D relief conversion
from .gpx_importer import load_gpx, project_track, resample_line
from .geometry import local_metric_crs, compute_bounds
from .topography import download_dem, read_dem_reprojected
from .mesh_builder import make_mesh
from .route_builder import build_route_mesh
from .exporter import export_stl, export_3mf
from .visualizer import visualize_3d

__all__ = [
    "load_gpx", "project_track", "resample_line",
    "local_metric_crs", "compute_bounds",
    "download_dem", "read_dem_reprojected",
    "make_mesh", "build_route_mesh",
    "export_stl", "export_3mf",
    "visualize_3d"
]
