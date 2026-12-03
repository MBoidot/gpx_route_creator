#!/usr/bin/env python3
"""
Script interactif pour convertir un GPX en STL 3D avec relief.
- Gère la mer à altitude 0
- Ajoute la route en relief
"""

import os
import sys
from pathlib import Path
from tkinter import Tk
from tkinter.filedialog import askopenfilename
import numpy as np
import rasterio

# Ajouter le dossier modules au path
sys.path.insert(0, str(Path(__file__).parent))

# Import parameters
from parameter import (
    MAX_DIMENSION_MM,
    BASE_MM,
    MARGIN_KM,
    RELIEF_MM,
    VERTICAL_EXAGGERATION,
    SEA_LEVEL_M,
    ROUTE_WIDTH_MM,
    ROUTE_HEIGHT_MM,
    ROUTE_SAMPLE_STEP_M,
    MAX_GRID,
    OUTPUT_DIR,
)


def main():
    print("=" * 60)
    print("GPX to 3D Relief STL Converter")
    print("=" * 60)

    # 1. Demander le GPX
    print("Select your GPX file using the file browser...")
    
    # Create a root window and hide it
    root = Tk()
    root.withdraw()
    
    # Open file dialog
    gpx_path = askopenfilename(
        title="Select GPX File",
        filetypes=[("GPX Files", "*.gpx"), ("All Files", "*.*")]
    )
    
    if not gpx_path:
        print("No file selected. Exiting.")
        return
    
    if not os.path.exists(gpx_path):
        print(f"ERROR: File not found: {gpx_path}")
        return

    # 2. Always prompt for DEM file
    print("\nSelect your DEM file (GeoTIFF format)...")
    dem_path = askopenfilename(
        title="Select DEM File",
        filetypes=[("GeoTIFF Files", "*.tif;*.tiff"), ("All Files", "*.*")]
    )
    if not dem_path:
        print("  No DEM file selected. Exiting.")
        return
    if not os.path.exists(dem_path):
        print(f"  ERROR: DEM file not found: {dem_path}")
        return
    
     # 3. Use hardcoded parameters
    max_dimension_mm = MAX_DIMENSION_MM
    margin_km = MARGIN_KM
    base_mm = BASE_MM
    relief_mm = RELIEF_MM
    route_height_mm = ROUTE_HEIGHT_MM
    route_width_mm = ROUTE_WIDTH_MM
    sea_level_m = SEA_LEVEL_M
    vertical_exaggeration = VERTICAL_EXAGGERATION

    # 4. Output name - use GPX filename
    gpx_filename = os.path.splitext(os.path.basename(gpx_path))[0]
    output_name = gpx_filename

    print("\nProcessing...")

    # Importer les modules
    from modules.gpx_importer import load_gpx, project_track, resample_line
    from modules.geometry import (
        local_metric_crs,
        compute_bounds,
        compute_grid_dimensions,
    )
    from modules.topography import read_dem_reprojected, reproject_dem_to_crs
    from modules.mesh_builder import make_mesh
    from modules.exporter import export_stl, check_watertight
    from shapely.geometry import LineString

    # Ensure output directory exists
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Load DEM to get its bounds first
    print("Loading DEM...")
    with rasterio.open(dem_path) as src:
        dem_crs = src.crs
        dem_bounds = src.bounds
        print(f"  DEM CRS: {dem_crs}")
        print(f"  DEM Bounds: {dem_bounds}")
    
    # Charger le GPX
    print("Loading GPX...")
    lonlat = load_gpx(gpx_path)
    
    # Convert DEM bounds to same CRS as GPX for comparison
    # First, get GPX bounds in its native CRS (EPSG:4326)
    gpx_min_lon, gpx_min_lat = np.min(lonlat[:, 0]), np.min(lonlat[:, 1])
    gpx_max_lon, gpx_max_lat = np.max(lonlat[:, 0]), np.max(lonlat[:, 1])
    
    # Add margin to GPX bounds (in degrees - approximate)
    # 1 degree ≈ 111 km, so margin_km / 111 ≈ margin in degrees
    margin_deg = margin_km / 111.0
    gpx_min_lon -= margin_deg
    gpx_min_lat -= margin_deg
    gpx_max_lon += margin_deg
    gpx_max_lat += margin_deg
    
    print(f"  GPX Bounds (with margin): lon=[{gpx_min_lon:.6f}, {gpx_max_lon:.6f}], lat=[{gpx_min_lat:.6f}, {gpx_max_lat:.6f}]")
    
    # Check if DEM covers the GPX area
    # Convert DEM bounds to lat/lon if needed
    if dem_crs is not None:
        try:
            from pyproj import CRS, Transformer
            dem_crs_obj = CRS(dem_crs)
            if not dem_crs_obj.is_geographic:
                # DEM is in projected CRS, convert bounds to lat/lon
                transformer = Transformer.from_crs(dem_crs, "EPSG:4326", always_xy=True)
                dem_min_lon, dem_min_lat = transformer.transform(dem_bounds.left, dem_bounds.bottom)
                dem_max_lon, dem_max_lat = transformer.transform(dem_bounds.right, dem_bounds.top)
            else:
                # DEM is already in geographic CRS
                dem_min_lon, dem_min_lat = dem_bounds.left, dem_bounds.bottom
                dem_max_lon, dem_max_lat = dem_bounds.right, dem_bounds.top
            
            print(f"  DEM Bounds (lat/lon): lon=[{dem_min_lon:.6f}, {dem_max_lon:.6f}], lat=[{dem_min_lat:.6f}, {dem_max_lat:.6f}]")
            
            # Check coverage
            if (gpx_min_lon < dem_min_lon or gpx_max_lon > dem_max_lon or
                gpx_min_lat < dem_min_lat or gpx_max_lat > dem_max_lat):
                print("\nERROR: DEM does not cover the GPX track area with the specified margin.")
                print(f"  GPX needs: lon=[{gpx_min_lon:.6f}, {gpx_max_lon:.6f}], lat=[{gpx_min_lat:.6f}, {gpx_max_lat:.6f}]")
                print(f"  DEM covers: lon=[{dem_min_lon:.6f}, {dem_max_lon:.6f}], lat=[{dem_min_lat:.6f}, {dem_max_lat:.6f}]")
                print("  Please provide a DEM file that covers a larger area.")
                return
        except Exception as e:
            print(f"  WARNING: Could not verify DEM coverage: {e}")
            print("  Proceeding with caution...")
    
    # Determine target CRS from DEM
    dem_crs_obj = CRS(dem_crs)
    is_geographic = dem_crs_obj.is_geographic
    
    if is_geographic:
        # DEM is in degrees (e.g., EPSG:4326), create local UTM for metric operations
        target_crs = local_metric_crs(lonlat[:, 0], lonlat[:, 1])
        print(f"  DEM is geographic, using local UTM: {target_crs}")
        
        # Reproject DEM to target CRS and save as temporary file
        print("  Reprojecting DEM to target CRS...")
        dem_path = reproject_dem_to_crs(dem_path, target_crs)
        if dem_path is None:
            print("  ERROR: Failed to reproject DEM")
            return
    else:
        # DEM is in a projected CRS - check if it uses meters
        try:
            axis_info = dem_crs_obj.axis_info
            if axis_info and len(axis_info) > 0:
                unit_name = axis_info[0].unit_name
                if unit_name == 'metre' or unit_name is None:
                    target_crs = dem_crs
                    print(f"  Using DEM's projected CRS: {target_crs}")
                else:
                    print(f"  WARNING: DEM CRS uses non-metric units ({unit_name}), using local UTM")
                    target_crs = local_metric_crs(lonlat[:, 0], lonlat[:, 1])
                    print(f"  Using local UTM: {target_crs}")
                    dem_path = reproject_dem_to_crs(dem_path, target_crs)
                    if dem_path is None:
                        print("  ERROR: Failed to reproject DEM")
                        return
            else:
                target_crs = dem_crs
                print(f"  Using DEM's projected CRS: {target_crs}")
        except Exception as e:
            print(f"  WARNING: Could not determine CRS units: {e}, using local UTM")
            target_crs = local_metric_crs(lonlat[:, 0], lonlat[:, 1])
            print(f"  Using local UTM: {target_crs}")
            dem_path = reproject_dem_to_crs(dem_path, target_crs)
            if dem_path is None:
                print("  ERROR: Failed to reproject DEM")
                return

    # Get DEM bounds in target CRS (meters)
    with rasterio.open(dem_path) as src:
        dem_bounds_meters = src.bounds
        dem_width_m = dem_bounds_meters.right - dem_bounds_meters.left
        dem_height_m = dem_bounds_meters.top - dem_bounds_meters.bottom
        dem_aspect = dem_width_m / dem_height_m
    
    print(f"  DEM size in target CRS: {dem_width_m:.2f}m x {dem_height_m:.2f}m")
    print(f"  DEM aspect ratio: {dem_aspect:.4f}")

    xy = project_track(lonlat, target_crs)
    line = LineString(xy)
    distance_km = line.length / 1000.0
    print(f"  Track: {len(lonlat)} points, {distance_km:.1f} km")
    
    # Calculate model dimensions based on DEM aspect ratio and max_dimension
    if dem_aspect >= 1:
        # DEM is wider than tall
        width_mm = max_dimension_mm
        height_mm = max_dimension_mm / dem_aspect
    else:
        # DEM is taller than wide
        height_mm = max_dimension_mm
        width_mm = max_dimension_mm * dem_aspect
    
    print(f"  Model dimensions: {width_mm:.2f}mm x {height_mm:.2f}mm (max: {max_dimension_mm}mm)")
    
    # Calculer les bounds
    target_aspect = width_mm / height_mm
    bounds = compute_bounds(xy, margin_km, target_aspect)
    print(f"  Bounds: {bounds}")
    
    # Check if bounds fit within DEM
    bounds_width = bounds[2] - bounds[0]
    bounds_height = bounds[3] - bounds[1]
    if bounds_width > dem_width_m or bounds_height > dem_height_m:
        print("\nERROR: GPX track with margin exceeds DEM coverage.")
        print(f"  Required area: {bounds_width:.2f}m x {bounds_height:.2f}m")
        print(f"  DEM coverage: {dem_width_m:.2f}m x {dem_height_m:.2f}m")
        print("  Please provide a DEM file that covers a larger area or reduce the margin.")
        return
    
    # Calculer la grille
    cols, rows = compute_grid_dimensions(bounds, width_mm, height_mm, MAX_GRID)
    print(f"  Grid: {cols}x{rows}")

    # Lire et reprojeter le DEM
    print("Processing DEM...")
    print(f"  Target CRS: {target_crs}")
    print(f"  Bounds: {bounds}")
    
    # Debug: check reprojected DEM bounds
    with rasterio.open(dem_path) as src:
        print(f"  DEM CRS after reprojection: {src.crs}")
        print(f"  DEM Bounds after reprojection: {src.bounds}")
    
    dem, transform, nodata_mask = read_dem_reprojected(
        dem_path, target_crs, bounds, cols, rows
    )

    # Traiter les altitudes
    sea_mask = (dem <= sea_level_m) | nodata_mask
    land = dem[~sea_mask]
    if land.size == 0:
        print("ERROR: No land elevations found.")
        return

    zmin = min(float(np.nanmin(land)), sea_level_m)
    zmax = float(np.nanpercentile(land, 99.7))
    if zmax <= zmin:
        zmax = zmin + 1.0

    relief_scale = relief_mm / (zmax - zmin) * vertical_exaggeration
    z = (dem - zmin) * relief_scale
    z = np.clip(z, 0, relief_mm * vertical_exaggeration)
    z[sea_mask] = 0  # Mer à 0
    z += base_mm  # Ajouter le socle

    # Flip z vertically to match ascending y_mm
    z = z[::-1, :]

    # Grille en mm (y ascending from 0 to height_mm)
    x_mm = np.linspace(0, width_mm, cols)
    y_mm = np.linspace(0, height_mm, rows)

    # Route en mm
    rx = (xy[:, 0] - bounds[0]) / (bounds[2] - bounds[0]) * width_mm
    ry = (xy[:, 1] - bounds[1]) / (bounds[3] - bounds[1]) * height_mm
    route_xy_mm = resample_line(
        np.column_stack([rx, ry]), ROUTE_SAMPLE_STEP_M / ((bounds[2] - bounds[0]) / width_mm)
    )

    # Construire le maillage
    print("Building 3D mesh...")
    mesh = make_mesh(
        z,
        x_mm,
        y_mm,
        base_mm,
        sea_mask,
        0.0,
        route_xy_mm,
        route_width_mm,
        route_height_mm,
    )
    mesh.remove_unreferenced_vertices()

    # Exporter
    print("Exporting STL...")
    stl_path = Path(OUTPUT_DIR) / f"{output_name}.stl"
    export_stl(mesh, stl_path)

    # Vérifier
    is_watertight, volume = check_watertight(mesh)
    print(f"\nDone!")
    print(f"  STL saved to: {stl_path.resolve()}")
    print(f"  Watertight: {is_watertight}")
    print(f"  Volume: {volume:.1f} mm³")
    print(f"  DEM cached in: {os.path.dirname(dem_path)}")

    if not is_watertight:
        print("  WARNING: Mesh is not watertight (route is overlapping shell)")


if __name__ == "__main__":
    main()
