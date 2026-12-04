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
ROUTE_PROFILE = "round"  # "round": cylinder (diameter = width) | "rect": box (width x height)

# Grid Parameters
MAX_GRID = 700

# File Paths
GPX_DIR = "GPX"
DEM_CACHE_DIR = "GeoTiff"
OUTPUT_DIR = "stl_exports"

# Thresholds
MAX_NODATA_PERCENTAGE = 0.15  # Maximum allowed percentage of missing DEM data
MIN_TRACK_POINTS = 2  # Minimum number of points required in GPX track
