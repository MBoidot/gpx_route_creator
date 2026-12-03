"""
Topography Module
- Téléchargement automatique des MNT (SRTM, IGN)
- Lecture et reprojection des données DEM
- Gestion des zones sans données (océan)
"""

import os
import tempfile
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject
from rasterio.merge import merge
from scipy.ndimage import distance_transform_edt
import requests
from pathlib import Path
import zipfile
import shutil
from typing import List, Tuple, Optional
from pyproj import Transformer


def get_srtm_tile_identifier(lat: float, lon: float) -> Tuple[str, str]:
    """
    Retourne l'identifiant d'une tuile SRTM pour des coordonnées données.
    
    Args:
        lat: Latitude en degrés décimaux
        lon: Longitude en degrés décimaux
        
    Returns:
        tuple: (lon_str, lat_str) pour l'URL SRTM
    """
    lat_tile = int(np.floor(lat))
    lon_tile = int(np.floor(lon))
    
    lat_str = f"{abs(lat_tile):02d}" + ("S" if lat_tile < 0 else "N")
    lon_str = f"{abs(lon_tile):03d}" + ("W" if lon_tile < 0 else "E")
    
    return lon_str, lat_str


def download_srtm_tile(lat: float, lon: float, cache_dir: str = None) -> Optional[str]:
    """
    Télécharge une tuile SRTM (90m) pour les coordonnées données.
    Utilise le site CGIAR.
    
    Args:
        lat: Latitude (degrés décimaux)
        lon: Longitude (degrés décimaux)
        cache_dir: Dossier pour cache les tuiles téléchargées
        
    Returns:
        str: Chemin vers le fichier TIFF téléchargé, ou None si échec
    """
    lon_str, lat_str = get_srtm_tile_identifier(lat, lon)
    
    # Créer le dossier de cache si nécessaire
    if cache_dir is None:
        cache_dir = os.path.join(tempfile.gettempdir(), "srtm_cache")
    os.makedirs(cache_dir, exist_ok=True)
    
    # Nom du fichier cache
    tif_name = f"srtm_{lon_str}_{lat_str}.tif"
    tif_path = os.path.join(cache_dir, tif_name)
    
    # Si déjà en cache, retourner le chemin
    if os.path.exists(tif_path):
        print(f"Using cached SRTM tile: {tif_path}")
        return tif_path
    
    # URL CGIAR (SRTM v4.1, 90m)
    url = f"https://srtm.csi.cgiar.org/wp-content/releases/SRTM/V4.1/SRTM_Data_GeoTiff/srtm_{lon_str}_{lat_str}.zip"
    zip_path = os.path.join(cache_dir, f"srtm_{lon_str}_{lat_str}.zip")
    
    print(f"Downloading SRTM tile {lon_str}_{lat_str} from CGIAR...")
    try:
        response = requests.get(url, stream=True, timeout=60)
        response.raise_for_status()
        
        with open(zip_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        
        # Extraction
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(cache_dir)
        
        # Trouver et renommer le fichier .tif
        extracted_files = [f for f in os.listdir(cache_dir) if f.endswith('.tif')]
        if extracted_files:
            for f in extracted_files:
                src = os.path.join(cache_dir, f)
                if os.path.basename(src) != tif_name:
                    os.rename(src, tif_path)
        
        # Nettoyer le zip
        if os.path.exists(zip_path):
            os.remove(zip_path)
        
        if os.path.exists(tif_path):
            print(f"SRTM tile saved to: {tif_path}")
            return tif_path
        else:
            print(f"No TIFF file found in archive for {lon_str}_{lat_str}")
            return None
            
    except Exception as e:
        print(f"Failed to download from CGIAR: {e}")
        return None


def get_required_srtm_tiles(bounds: Tuple[float, float, float, float], crs) -> List[Tuple[float, float]]:
    """
    Détermine toutes les tuiles SRTM nécessaires pour couvrir une bounding box.
    
    Args:
        bounds: (minx, miny, maxx, maxy) en mètres (dans le CRS local)
        crs: Système de coordonnées (pour convertir en lat/lon)
        
    Returns:
        List[Tuple[float, float]]: Liste de (lat, lon) des coins sud-ouest des tuiles nécessaires
    """
    # Convertir les bounds en lat/lon
    transformer = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    
    # Coins de la bounding box en lat/lon
    minx, miny, maxx, maxy = bounds
    lon_min, lat_min = transformer.transform(minx, miny)
    lon_max, lat_max = transformer.transform(maxx, maxy)
    
    # Déterminer les tuiles SRTM (1°x1°) nécessaires
    required_tiles = []
    
    # Parcourir toutes les tuiles qui intersectent la bounding box
    for lat in range(int(np.floor(lat_min)), int(np.ceil(lat_max)) + 1):
        for lon in range(int(np.floor(lon_min)), int(np.ceil(lon_max)) + 1):
            # Vérifier si cette tuile intersecte notre zone
            tile_min_lat = lat
            tile_max_lat = lat + 1
            tile_min_lon = lon
            tile_max_lon = lon + 1
            
            # Intersection simple
            if not (tile_max_lat < lat_min or tile_min_lat > lat_max or
                    tile_max_lon < lon_min or tile_min_lon > lon_max):
                required_tiles.append((lat, lon))
    
    return required_tiles


def download_and_merge_srtm(bounds: Tuple[float, float, float, float], crs, cache_dir: str = None) -> Optional[str]:
    """
    Télécharge toutes les tuiles SRTM nécessaires pour couvrir une bounding box
    et les assemble en un seul fichier GeoTIFF.
    
    Args:
        bounds: (minx, miny, maxx, maxy) en mètres
        crs: Système de coordonnées
        cache_dir: Dossier de cache
        
    Returns:
        str: Chemin vers le DEM assemblé, ou None si échec
    """
    # Déterminer les tuiles nécessaires
    required_tiles = get_required_srtm_tiles(bounds, crs)
    print(f"Found {len(required_tiles)} SRTM tiles needed for bounds")
    
    if not required_tiles:
        print("No SRTM tiles needed (bounds too small?)")
        return None
    
    # Télécharger toutes les tuiles
    tile_paths = []
    for lat, lon in required_tiles:
        tile_path = download_srtm_tile(lat, lon, cache_dir)
        if tile_path:
            tile_paths.append(tile_path)
    
    if not tile_paths:
        print("No SRTM tiles downloaded successfully")
        return None
    
    # Assembler les tuiles en un seul fichier
    print(f"Merging {len(tile_paths)} SRTM tiles...")
    merged_path = os.path.join(cache_dir or tempfile.gettempdir(), "merged_dem.tif")
    
    try:
        # Ouvrir toutes les tuiles
        src_files = [rasterio.open(tp) for tp in tile_paths]
        
        # Fusionner
        merged, transform = merge(src_files)
        
        # Copier le profil du premier fichier
        profile = src_files[0].profile.copy()
        profile.update({
            'height': merged.shape[1],
            'width': merged.shape[2],
            'transform': transform
        })
        
        # Écrire le fichier fusionné
        with rasterio.open(merged_path, 'w', **profile) as dst:
            dst.write(merged)
        
        # Fermer tous les fichiers
        for src in src_files:
            src.close()
        
        print(f"Merged DEM saved to: {merged_path}")
        return merged_path
        
    except Exception as e:
        print(f"Failed to merge SRTM tiles: {e}")
        return None


def download_dem(bounds, crs, source="srtm"):
    """
    Télécharge automatiquement un MNT couvrant la zone spécifiée.
    
    Args:
        bounds: Limites (minx, miny, maxx, maxy) en mètres
        crs: Système de coordonnées
        source: Source des données ('srtm' ou 'ign')
        
    Returns:
        str: Chemin vers le fichier DEM téléchargé
    """
    if source == "srtm":
        return download_and_merge_srtm(bounds, crs)
    elif source == "ign":
        return download_ign_dem(bounds, crs)
    else:
        raise ValueError(f"Unknown DEM source: {source}")


def download_ign_dem(bounds, crs):
    """
    Télécharge les données MNT de l'IGN pour la France.
    
    Args:
        bounds: Limites (minx, miny, maxx, maxy) en mètres
        crs: Système de coordonnées (ex: EPSG:3942 pour RGF93 / Lambert-93)
        
    Returns:
        str: Chemin vers le fichier TIFF téléchargé
    """
    # L'IGN propose des données via WMS/WCS ou en téléchargement direct
    # Pour simplifier, on utilise le service WCS de l'IGN
    # Nécessite de connaître la zone et le système de coordonnées
    
    # Exemple pour la France métropolitaine (RGF93 / Lambert-93)
    # URL WCS: https://wxs.ign.fr/altimetrie/geoportail/wcs?
    
    # Pour l'instant, on retourne None car l'implémentation complète nécessite
    # une clé API ou un accès authentifié
    print("IGN DEM download not yet implemented (requires API key)")
    return None


def reproject_dem_to_crs(dem_path, dst_crs):
    """
    Reprojects a DEM to a new CRS and saves it as a temporary file.
    
    Args:
        dem_path: Path to the source DEM file
        dst_crs: Target CRS
        
    Returns:
        str: Path to the reprojected DEM file, or None if failed
    """
    import tempfile
    import os
    
    with rasterio.open(dem_path) as src:
        if src.crs is None:
            raise ValueError("DEM has no CRS. Supply a georeferenced GeoTIFF.")
        
        # Create output profile
        profile = src.profile.copy()
        profile['crs'] = dst_crs
        
        # Calculate new transform and dimensions
        # Use the same resolution in the new CRS
        # For simplicity, we'll use the same number of pixels
        height = src.height
        width = src.width
        
        # Calculate bounds in destination CRS
        # Transform the four corners
        transformer = Transformer.from_crs(src.crs, dst_crs, always_xy=True)
        
        # Get source bounds
        src_bounds = src.bounds
        
        # Transform corners to destination CRS
        corners = [
            (src_bounds.left, src_bounds.bottom),
            (src_bounds.right, src_bounds.bottom),
            (src_bounds.right, src_bounds.top),
            (src_bounds.left, src_bounds.top),
        ]
        dst_corners = [transformer.transform(x, y) for x, y in corners]
        
        # Calculate new bounds
        dst_x_coords = [p[0] for p in dst_corners]
        dst_y_coords = [p[1] for p in dst_corners]
        dst_minx, dst_miny = min(dst_x_coords), min(dst_y_coords)
        dst_maxx, dst_maxy = max(dst_x_coords), max(dst_y_coords)
        
        # Create new transform
        dst_transform = rasterio.transform.from_bounds(
            dst_minx, dst_miny, dst_maxx, dst_maxy, width, height
        )
        
        profile.update({
            'transform': dst_transform,
            'width': width,
            'height': height
        })
        
        # Create temporary output file
        temp_dir = tempfile.gettempdir()
        output_path = os.path.join(temp_dir, f"reprojected_dem_{os.path.basename(dem_path)}")
        
        try:
            with rasterio.open(output_path, 'w', **profile) as dst:
                reproject(
                    source=rasterio.band(src, 1),
                    destination=rasterio.band(dst, 1),
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=dst_transform,
                    dst_crs=dst_crs,
                    resampling=Resampling.bilinear,
                    src_nodata=src.nodata,
                    dst_nodata=src.nodata,
                )
            
            print(f"  DEM reprojected and saved to: {output_path}")
            return output_path
            
        except Exception as e:
            print(f"  ERROR: Failed to reproject DEM: {e}")
            if os.path.exists(output_path):
                os.remove(output_path)
            return None


def read_dem_reprojected(dem_path, dst_crs, bounds, width, height):
    """
    Lit un DEM et le reprojette dans le système de coordonnées et les limites souhaités.
    
    Args:
        dem_path: Chemin vers le fichier DEM (GeoTIFF)
        dst_crs: Système de coordonnées de destination
        bounds: Limites (minx, miny, maxx, maxy) - units depend on dst_crs
        width: Nombre de colonnes
        height: Nombre de lignes
        
    Returns:
        tuple: (dem_array, transform, nodata_mask)
            - dem_array: Tableau numpy des altitudes
            - transform: Transformation affine pour la grille
            - nodata_mask: Masque des zones sans données
    """
    minx, miny, maxx, maxy = bounds
    transform = rasterio.transform.from_bounds(minx, miny, maxx, maxy, width, height)
    dst = np.full((height, width), np.nan, dtype=np.float32)
    
    with rasterio.open(dem_path) as src:
        if src.crs is None:
            raise ValueError("DEM has no CRS. Supply a georeferenced GeoTIFF.")
        
        # Get source CRS
        src_crs = src.crs
        
        # Debug output
        print(f"    read_dem_reprojected: src_crs={src_crs}, dst_crs={dst_crs}")
        print(f"    read_dem_reprojected: src_bounds={src.bounds}")
        print(f"    read_dem_reprojected: dst_bounds={bounds}")
        
        reproject(
            source=rasterio.band(src, 1),
            destination=dst,
            src_transform=src.transform,
            src_crs=src_crs,
            dst_transform=transform,
            dst_crs=dst_crs,
            resampling=Resampling.bilinear,
            src_nodata=src.nodata,
            dst_nodata=np.nan,
        )
    
    # Remplir les petites zones sans données
    invalid = ~np.isfinite(dst)
    ocean_or_nodata = invalid.copy()
    
    if invalid.any():
        if invalid.mean() > 0.15:
            raise ValueError(
                f"{invalid.mean():.1%} of the rectangle has no DEM coverage. "
                "Use a DEM covering the whole rectangle (including sea)."
            )
        
        inds = distance_transform_edt(invalid, return_distances=False, return_indices=True)
        dst[invalid] = dst[tuple(inds[:, invalid])]
    
    return dst, transform, ocean_or_nodata
