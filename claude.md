# GPX to 3D Relief STL Converter - Project Documentation

## Overview

This project converts GPX track files into 3D printable STL models with topographic relief. It automatically downloads elevation data (DEM) from sources like SRTM or IGN, processes the terrain, and generates a watertight 3D mesh suitable for 3D printing.

## Project Structure

```
Topo marseille napoli/
├── main.py                # Primary interactive GUI script with file dialogs
├── parameter.py           # Hardcoded default parameters
├── requirements_gpx_relief.txt # Python dependencies
├── claude.md              # This documentation file
├── GPX/                  # Sample GPX track files
│   ├── Marseille_Napoli_0_Full.gpx
│   ├── Sortie_vélo_dans_l_après_midi.gpx
│   ├── Course_à_pied_dans_l_après_midi.gpx
│   └── ultra_raid_la_meije_galibier_cerces_23_concurrents-14316318-1695037955-735.gpx
├── GeoTiff/              # DEM cache and output files
│   └── output_hh.tif
├── stl_exports/          # Generated STL output files
│   ├── gpx_relief.stl
│   └── test_flat_terrain.stl
└── modules/              # Core functionality modules
    ├── __init__.py
    ├── gpx_importer.py    # GPX file loading and processing
    ├── geometry.py        # Coordinate systems and bounds calculations
    ├── topography.py      # DEM downloading and processing
    ├── mesh_builder.py    # 3D mesh generation
    ├── route_builder.py   # Route mesh generation (alternative implementation)
    ├── exporter.py        # STL and 3MF export functionality
    └── visualizer.py      # 3D and 2D visualization tools
```

## Main Workflows

### 1. Interactive GUI Workflow (main.py)

The primary entry point for the application. User-friendly interface with file browsers and prompts for parameter configuration.

**Key Features:**
- File dialog for GPX and DEM selection
- Interactive parameter input with defaults from parameter.py
- Progress feedback during processing
- DEM coverage validation (checks if DEM covers GPX track with margin)
- Automatic model dimension calculation based on DEM aspect ratio
- Sea level flattening
- Raised route visualization
- Watertight mesh validation

**Note:** Auto-download workflow has been removed. Users must always provide a DEM file.

**Usage:**
```bash
python main.py
# Follow prompts to select GPX file, DEM file, and configure parameters
```

## Module Architecture

### modules/gpx_importer.py

**Purpose:** Load and process GPX track files

**Key Functions:**
- `load_gpx(path)`: Load GPX file and extract track points, removing consecutive duplicates
- `project_track(lonlat, target_crs)`: Project GPS coordinates to local metric CRS (UTM)
- `resample_line(coords, step_m)`: Resample line to have regularly spaced points

**Dependencies:** gpxpy, numpy, shapely, pyproj

### modules/geometry.py

**Purpose:** Geometric calculations and coordinate system management

**Key Functions:**
- `local_metric_crs(lon, lat)`: Create appropriate UTM CRS based on average coordinates
- `compute_bounds(xy, margin_km, target_aspect)`: Calculate bounding box with margin and aspect ratio
- `compute_grid_dimensions(bounds, width_mm, height_mm, max_grid)`: Determine grid resolution

**Dependencies:** numpy, pyproj, shapely

### modules/topography.py

**Purpose:** Digital Elevation Model (DEM) handling

**Key Functions:**
- `download_srtm_tile(lat, lon, cache_dir)`: Download single SRTM tile from CGIAR
- `get_required_srtm_tiles(bounds, crs)`: Determine which SRTM tiles cover the area
- `download_and_merge_srtm(bounds, crs)`: Download and merge all required SRTM tiles
- `download_dem(bounds, crs, source)`: Main DEM download function (SRTM or IGN)
- `reproject_dem_to_crs(dem_path, dst_crs)`: Reproject DEM to target coordinate system
- `read_dem_reprojected(dem_path, dst_crs, bounds, width, height)`: Read and reproject DEM to match target grid

**Dependencies:** numpy, rasterio, scipy, requests, pyproj

### modules/mesh_builder.py

**Purpose:** 3D mesh generation for terrain and route

**Key Functions:**
- `make_mesh(z_mm, x_mm, y_mm, base_mm, sea_mask, sea_drop_mm, route_xy_mm, route_width_mm, route_height_mm)`: Create complete terrain mesh with base and optional route
- `build_route_mesh(route_xy_mm, z_mm, x_mm, y_mm, route_width_mm, route_height_mm)`: Create route as semi-tube mesh facing downward (appears as dome from top view)

**Algorithm:**
1. Creates top surface vertices from elevation grid
2. Creates bottom surface at z=0
3. Creates side walls connecting top and bottom
4. Optionally adds route mesh on top of terrain
5. Ensures watertight mesh by proper face orientation

**Note:** The route mesh is generated as a downward-facing half-tube, which appears as a small dome when viewed from above.

**Dependencies:** numpy, trimesh, shapely, scipy

### modules/route_builder.py

**Purpose:** Alternative route mesh generation (cylinder-based approach)

**Key Functions:**
- `build_route_mesh()`: Create route using cylinder segments for each track segment

**Note:** This appears to be an alternative implementation to the route building in mesh_builder.py

**Dependencies:** numpy, trimesh, shapely, scipy

### modules/exporter.py

**Purpose:** Export 3D models to various formats

**Key Functions:**
- `export_stl(mesh, output_path)`: Export mesh to STL format
- `export_3mf(mesh, output_path)`: Export mesh to 3MF format (requires meshio or py3mf)
- `check_watertight(mesh)`: Verify mesh is watertight and calculate volume

**Dependencies:** trimesh, meshio (optional), py3mf (optional)

### modules/visualizer.py

**Purpose:** 2D and 3D visualization of results

**Key Functions:**
- `visualize_3d(mesh, route_mesh, dem, x_mm, y_mm, route_xy_mm, show, screenshot_path)`: Interactive 3D visualization using pyvista
- `visualize_dem_2d(dem, x_mm, y_mm, route_xy_mm, show, screenshot_path)`: 2D matplotlib visualization

**Dependencies:** numpy, pyvista, matplotlib

## Data Flow

1. **Input Processing:**
   - Load GPX file → Extract track points (lon/lat)
   - Project to local UTM CRS → Get metric coordinates (x/y in meters)
   - Calculate bounding box with margin and aspect ratio

2. **DEM Acquisition:**
   - Check if DEM provided or needs download
   - Download SRTM tiles covering the area
   - Merge tiles into single DEM
   - Reproject DEM to match target CRS and bounds

3. **Elevation Processing:**
   - Read DEM values for grid
   - Apply sea level mask (flatten ocean areas)
   - Calculate elevation statistics
   - Scale elevations to physical model dimensions
   - Apply vertical exaggeration
   - Optional Gaussian smoothing

4. **Mesh Generation:**
   - Create grid of vertices from elevation data
   - Generate top surface faces
   - Generate bottom surface (base) faces
   - Generate side wall faces
   - Optionally add route mesh on top
   - Clean and optimize mesh

5. **Export:**
   - Export STL file (main output)
   - Optionally export 3MF file
   - Generate PNG preview image
   - Generate JSON report with metadata
   - Validate watertightness

## Key Parameters

See `parameter.py` for hardcoded defaults.

### Model Dimensions
- `MAX_DIMENSION_MM`: Maximum physical model dimension in millimeters. The actual width and height are calculated based on the DEM's aspect ratio to maintain geographic proportions.
- `BASE_MM`: Base thickness in millimeters
- `MARGIN_KM`: Margin around track in kilometers

### Relief Parameters
- `RELIEF_MM`: Vertical relief range in mm before exaggeration
- `VERTICAL_EXAGGERATION`: Multiplier for vertical scale
- `SEA_LEVEL_M`: Elevation to flatten sea to (meters)
- `SEA_DROP_MM`: Lower sea surface relative to land datum (mm)
- `SMOOTH`: Gaussian smoothing sigma in grid cells (0 disables)

### Route Parameters
- `ROUTE_WIDTH_MM`: Raised route width in mm
- `ROUTE_HEIGHT_MM`: Raised route height in mm
- `ROUTE_SAMPLE_STEP_M`: Resampling step along GPX route in meters (ensures regularly spaced points for smooth mesh)

### Grid Parameters
- `MAX_GRID`: Maximum grid cells along longest side

### Relief Parameters
- `relief_mm`: Vertical relief range in mm before exaggeration (default: 12)
- `vertical_exaggeration`: Multiplier for vertical scale (default: 1.5)
- `sea_level_m`: Elevation to flatten sea to (default: 0)
- `sea_drop_mm`: Lower sea surface relative to land datum (default: 0)
- `smooth`: Gaussian smoothing sigma in grid cells (default: 0.6, 0 disables)

### Route Parameters
- `route_width_mm`: Raised route width in mm (default: 1.2)
- `route_height_mm`: Raised route height in mm (default: 1.0)
- `route_sample_step_m`: Resampling step along route in meters (default: 80)

### Grid Parameters
- `max_grid`: Maximum grid cells along longest side (default: 700)

## File Formats

### Input
- **GPX**: GPS Exchange Format containing track/route points
- **GeoTIFF**: Georeferenced DEM with elevation in meters

### Output
- **STL**: Stereolithography format for 3D printing
- **3MF**: 3D Manufacturing Format (optional)
- **PNG**: 2D preview image
- **JSON**: Metadata report

## Dependencies

Core dependencies (see requirements_gpx_relief.txt):
- gpxpy: GPX file parsing
- numpy: Numerical operations
- rasterio: GeoTIFF reading and reprojection
- pyproj: Coordinate system transformations
- shapely: Geometric operations
- scipy: Interpolation and distance transforms
- trimesh: 3D mesh operations
- matplotlib: 2D visualization
- pyvista: 3D visualization
- requests: HTTP requests for DEM download
- meshio: Optional 3MF export

## Usage Examples

### Interactive Usage
```bash
python main.py
# Select GPX file and DEM file using file dialogs
# All parameters use hardcoded defaults from parameter.py
# Output STL is saved to stl_exports/ directory with same name as GPX file
```

### Parameters Explanation

**Route Sample Step (ROUTE_SAMPLE_STEP_M):**
- Distance in meters between consecutive points when resampling the GPX track for route mesh generation
- Ensures regularly spaced points for smooth mesh
- Default: 80.0 meters

**Smooth (SMOOTH):**
- Gaussian smoothing sigma parameter (in grid cells)
- Smooths elevation data to reduce noise/jaggedness
- 0 = no smoothing (raw DEM data)
- Higher values = more smoothing (blurs terrain features)
- Default: 0.6 (moderate smoothing)

## Notes for Claude

### Code Organization
- The project follows a modular architecture with clear separation of concerns
- Each module has a specific responsibility and well-defined interfaces
- The main scripts (`gpx_relief_v2.py` and `run_gpx_to_stl.py`) orchestrate the workflow

### Important Patterns
1. **Coordinate Systems**: All spatial operations use pyproj for CRS management. GPX files are in EPSG:4326 (WGS84 lat/lon), converted to local UTM for metric operations.

2. **DEM Processing**: DEMs are reprojected to match the target CRS and bounds. Missing data areas are filled using distance transforms.

3. **Mesh Generation**: Uses trimesh for all 3D operations. The mesh is constructed as a watertight solid with top surface, bottom base, and side walls.

4. **Route Handling**: The route can be added as a raised feature on top of the terrain. Two implementations exist (mesh_builder.py and route_builder.py).

### Parameter Management
- Default parameters are defined in `parameter.py`
- Interactive parameters are prompted in `main.py` with defaults from `parameter.py`

### Error Handling
- File existence is validated before processing
- DEM coverage is checked (fails if >15% missing data)
- Watertightness is validated and reported
- Sea level handling ensures proper flattening

### Performance Considerations
- DEM tiles are cached to avoid re-downloading
- Grid resolution is automatically adjusted based on model size
- Large DEMs may require significant memory

## Troubleshooting

### Common Issues
1. **DEM Download Failures**: Check internet connection, try smaller area or provide local DEM file
2. **CRS Mismatch**: Ensure DEM and GPX are in compatible coordinate systems
3. **Memory Issues**: Reduce model size or margin for large areas
4. **No Land Data**: Check that the area has elevation data available

### Debugging Tips
- Enable debug output in topography.py for CRS and bounds information
- Check DEM coverage percentage in read_dem_reprojected
- Validate mesh watertightness with check_watertight

## Future Enhancements

Potential improvements:
1. Support for additional DEM sources (IGN, USGS, etc.)
2. Better route integration (smoother transitions with terrain)
3. Support for multiple tracks/routes in single model
4. Advanced smoothing and filtering options
5. Batch processing for multiple GPX files
6. GUI improvements with real-time preview
