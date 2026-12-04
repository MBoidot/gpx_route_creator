/*
 * Input readers: GPX tracks (DOMParser) and GeoTIFF DEMs (geotiff.js).
 * Both run locally in the browser; files are never sent anywhere.
 */
import { fromArrayBuffer } from 'https://cdn.jsdelivr.net/npm/geotiff@2.1.3/+esm';

const MAX_DEM_PIXELS = 60e6;  // larger rasters are downsampled on read to keep memory in check

/** Track points as interleaved lon, lat (Float64Array), consecutive duplicates removed. */
export function parseGpx(text) {
    const doc = new DOMParser().parseFromString(text, 'application/xml');
    if (doc.getElementsByTagName('parsererror').length) throw new Error('not a valid GPX (XML) file');

    let points = [...doc.getElementsByTagNameNS('*', 'trkpt')];
    if (!points.length) points = [...doc.getElementsByTagNameNS('*', 'rtept')];
    if (!points.length) throw new Error('no track or route points found');

    const out = [];
    for (const p of points) {
        const lon = parseFloat(p.getAttribute('lon')), lat = parseFloat(p.getAttribute('lat'));
        if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
        const n = out.length;
        if (n && out[n - 2] === lon && out[n - 1] === lat) continue;
        out.push(lon, lat);
    }
    if (out.length < 4) throw new Error('the GPX must contain at least two distinct points');
    return Float64Array.from(out);
}

const WGS84 = '+proj=longlat +datum=WGS84 +no_defs';
const GRS80 = '+ellps=GRS80 +towgs84=0,0,0,0,0,0,0';

/** proj4 definitions for common DEM projections, so most files need no network lookup. */
function knownCrs(code) {
    if (code === 4326) return WGS84;
    if (code === 4258) return `+proj=longlat ${GRS80} +no_defs`;
    if (code === 4269) return '+proj=longlat +datum=NAD83 +no_defs';
    if (code === 3857) return '+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs';
    if (code === 2154) return `+proj=lcc +lat_0=46.5 +lon_0=3 +lat_1=49 +lat_2=44 +x_0=700000 +y_0=6600000 ${GRS80} +units=m +no_defs`;
    if (code === 3035) return `+proj=laea +lat_0=52 +lon_0=10 +x_0=4321000 +y_0=3210000 ${GRS80} +units=m +no_defs`;
    if (code >= 32601 && code <= 32660) return `+proj=utm +zone=${code - 32600} +datum=WGS84 +units=m +no_defs`;
    if (code >= 32701 && code <= 32760) return `+proj=utm +zone=${code - 32700} +south +datum=WGS84 +units=m +no_defs`;
    if (code >= 25828 && code <= 25838) return `+proj=utm +zone=${code - 25800} ${GRS80} +units=m +no_defs`;
    return null;
}

async function crsDefinition(code) {
    const known = knownCrs(code);
    if (known) return known;
    // Only the EPSG code is sent, never the file
    for (const url of [`https://epsg.io/${code}.proj4`, `https://spatialreference.org/ref/epsg/${code}/proj4.txt`]) {
        try {
            const r = await fetch(url);
            if (!r.ok) continue;
            const def = (await r.text()).trim();
            if (def.startsWith('+proj')) return def;
        } catch { /* try the next source */ }
    }
    throw new Error(`unknown projection EPSG:${code}; reproject the DEM to WGS84 (EPSG:4326) or a UTM zone`);
}

/**
 * Read the first band of a GeoTIFF DEM.
 * Returns { dem, info } where dem is the structure Relief.buildModel expects.
 */
export async function readDem(buffer) {
    let tiff;
    try {
        tiff = await fromArrayBuffer(buffer);
    } catch {
        throw new Error('not a readable GeoTIFF file');
    }
    const image = await tiff.getImage();
    const W = image.getWidth(), H = image.getHeight();
    const keys = image.getGeoKeys() || {};

    let origin, resolution;
    try {
        origin = image.getOrigin();
        resolution = image.getResolution();
    } catch {
        throw new Error('the GeoTIFF has no georeferencing');
    }

    const projected = keys.GTModelTypeGeoKey === 1 || (keys.GTModelTypeGeoKey == null && keys.ProjectedCSTypeGeoKey);
    let code = projected ? keys.ProjectedCSTypeGeoKey : keys.GeographicTypeGeoKey;
    if (projected && (!code || code === 32767)) {
        throw new Error('the DEM uses a custom projection; reproject it to WGS84 (EPSG:4326) or a UTM zone');
    }
    if (!projected && (!code || code === 32767)) code = 4326;
    const crs = await crsDefinition(code);

    let [ox, oy] = origin;
    let [rx, ry] = resolution;
    if (keys.GTRasterTypeGeoKey === 2) { ox -= rx / 2; oy -= ry / 2; }  // PixelIsPoint, as GDAL does

    const scale = Math.max(1, Math.sqrt(W * H / MAX_DEM_PIXELS));
    const w = Math.round(W / scale), h = Math.round(H / scale);
    const options = { samples: [0] };
    if (scale > 1) Object.assign(options, { width: w, height: h, resampleMethod: 'bilinear' });
    const [band] = await image.readRasters(options);
    const data = band instanceof Float32Array ? band : Float32Array.from(band);
    rx *= W / w; ry *= H / h;

    const x1 = ox + w * rx, y1 = oy + h * ry;
    return {
        dem: {
            data, width: w, height: h, originX: ox, originY: oy, resX: rx, resY: ry,
            nodata: image.getGDALNoData(), crs,
            bounds: { left: Math.min(ox, x1), right: Math.max(ox, x1), bottom: Math.min(oy, y1), top: Math.max(oy, y1) },
        },
        info: `${W}×${H} px, EPSG:${code}${scale > 1 ? `, read at ${w}×${h}` : ''}`,
    };
}
