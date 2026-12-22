"""
Default Parameters for GPX to 3D Relief STL Converter

This module contains all hardcoded default parameters for the project.
These values are used throughout the codebase when no explicit parameter is provided.
"""

# Model Dimensions (in millimeters)
MAX_DIMENSION_MM = 200.0
BASE_MM = 5.0
MARGIN_KM = 3.0
MODEL_SHAPE = "rect"  # "rect" | "round" (disc centred on the track, diameter = MAX_DIMENSION_MM)

# Frame (inside MAX_DIMENSION_MM; 0 width = no frame)
FRAME_WIDTH_MM = 0.0
FRAME_HEIGHT_MM = 3.0  # above the top of the base plate

# Hollow terrain: shell open from below (e.g. for a light underneath)
SHELL_MODE = "solid"  # "solid" | "hollow"
SHELL_MM = 1.6        # shell thickness, measured perpendicular to the surface
PILLAR_DIAMETER_MM = 3.0   # pillars under the hollow terrain (0 = none)
PILLAR_SPACING_MM = 25.0   # lattice spacing; every island still gets at least one

# Relief Parameters
RELIEF_MM = 12.0
VERTICAL_EXAGGERATION = 1.5
SEA_LEVEL_M = 0.0
SEA_DROP_MM = 0.0
SMOOTH = 0.6

# Route Parameters
ROUTE_WIDTH_MM = 1.2
ROUTE_HEIGHT_MM = 1.0
ROUTE_SAMPLE_STEP_M = 80.0
ROUTE_SMOOTH_M = 100.0   # Gaussian smoothing along the track, in metres (0 = off)
ROUTE_PROFILE = "round"  # "round": cylinder (diameter = width) | "rect": box (width x height)
ROUTE_MODE = "raised"    # "raised": solid on the surface | "cut": vertical slot through the whole terrain

# Grid Parameters
MAX_GRID = 700          # export (and detail inset)
PREVIEW_MAX_GRID = 500  # the main 3D view uses MAX_GRID capped at this

# File Paths
GPX_DIR = "GPX"
DEM_CACHE_DIR = "GeoTiff"
OUTPUT_DIR = "stl_exports"

# Thresholds
MIN_TRACK_POINTS = 2  # Minimum number of points required in GPX track
