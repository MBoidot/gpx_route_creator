/*
 * Relief model pipeline: browser port of web/server.py build_model and modules/*.py.
 *
 * ES module, imported by the Web Worker (js/worker.js). The route cut needs the
 * Manifold WebAssembly library, which the worker loads and passes in.
 * Model units are millimetres, Z up, flat bottom at z = 0. Each body (terrain,
 * route, frame) is a closed solid with outward normals; the slicer merges them.
 */
import proj4 from 'https://cdn.jsdelivr.net/npm/proj4@2.23.0/+esm';

export const Relief = (() => {
    const FRAME_OVERLAP_MM = 0.5;      // frame reaches over the terrain edge so the slicer can merge them
    const MIN_FLOOR_MM = 0.4;          // lowest cavity ceiling, so the cavity never touches z = 0
    const MIN_GRID = 20;               // fewest grid cells along any side
    const DETAIL_STATS_GRID = 200;     // coarse grid giving the relief scaling of a detail patch
    const LOWPOLY_SAMPLE_GRID = 400;   // elevation grid under the low poly facets
    const LOWPOLY_JITTER = 0.3;        // random shift of the facet corners, in cells (< 0.5 keeps quads convex)
    const WGS84 = '+proj=longlat +datum=WGS84 +no_defs';

    // ---------- Coordinates ----------

    /** UTM zone around the mean track position (modules/geometry.py local_metric_crs). */
    function localUtm(lonlat) {
        let lon = 0, lat = 0;
        const n = lonlat.length / 2;
        for (let i = 0; i < n; i++) { lon += lonlat[2 * i]; lat += lonlat[2 * i + 1]; }
        lon /= n; lat /= n;
        const zone = Math.floor((lon + 180) / 6) + 1;
        return `+proj=utm +zone=${zone}${lat < 0 ? ' +south' : ''} +datum=WGS84 +units=m +no_defs`;
    }

    function converter(from, to) {
        if (from === to) return p => p;
        const c = proj4(from, to);
        return p => c.forward(p);
    }

    /** Bounding box of the DEM footprint in another CRS, following its edges (they curve when reprojected). */
    function footprintBounds(dem, toTarget) {
        const { left, right, bottom, top } = dem.bounds;
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        const steps = 32;
        for (let k = 0; k <= steps; k++) {
            const t = k / steps;
            const x = left + t * (right - left), y = bottom + t * (top - bottom);
            for (const p of [[x, bottom], [x, top], [left, y], [right, y]]) {
                const [px, py] = toTarget(p);
                if (px < x0) x0 = px; if (px > x1) x1 = px;
                if (py < y0) y0 = py; if (py > y1) y1 = py;
            }
        }
        return { left: x0, bottom: y0, right: x1, top: y1 };
    }

    /** Track bounding box plus margin, widened to the target aspect (geometry.py compute_bounds). */
    function computeBounds(xy, marginKm, aspect) {
        let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
        for (let i = 0; i < xy.length; i += 2) {
            minx = Math.min(minx, xy[i]); maxx = Math.max(maxx, xy[i]);
            miny = Math.min(miny, xy[i + 1]); maxy = Math.max(maxy, xy[i + 1]);
        }
        const m = marginKm * 1000;
        minx -= m; miny -= m; maxx += m; maxy += m;
        const cx = (minx + maxx) / 2, cy = (miny + maxy) / 2;
        let w = maxx - minx, h = maxy - miny;
        if (w / h < aspect) w = h * aspect; else h = w / aspect;
        return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2];
    }

    /** geometry.py compute_grid_dimensions */
    function gridDimensions(widthMm, heightMm, maxGrid) {
        const nLong = Math.max(MIN_GRID, Math.floor(maxGrid));
        if (widthMm >= heightMm) return [nLong, Math.max(MIN_GRID, Math.floor(nLong * heightMm / widthMm))];
        return [Math.max(MIN_GRID, Math.floor(nLong * widthMm / heightMm)), nLong];
    }

    // ---------- DEM sampling ----------

    /** Bilinear sampler in the DEM's own CRS; NaN outside the raster or where only nodata is around. */
    function demSampler(dem) {
        const { data, width: W, height: H, originX, originY, resX, resY } = dem;
        const nodata = dem.nodata == null ? null : Math.fround(dem.nodata);
        const value = (i, j) => {
            const v = data[j * W + i];
            return v === nodata ? NaN : v;
        };
        return (x, y) => {
            const fx = (x - originX) / resX - 0.5;
            const fy = (y - originY) / resY - 0.5;
            if (!(fx >= -0.5 && fy >= -0.5 && fx <= W - 0.5 && fy <= H - 0.5)) return NaN;
            const i0 = Math.floor(fx), j0 = Math.floor(fy);
            const tx = fx - i0, ty = fy - j0;
            let sum = 0, wsum = 0;
            for (let dj = 0; dj < 2; dj++) {
                const j = Math.min(Math.max(j0 + dj, 0), H - 1);
                const wy = dj ? ty : 1 - ty;
                for (let di = 0; di < 2; di++) {
                    const w = wy * (di ? tx : 1 - tx);
                    if (w <= 0) continue;
                    const v = value(Math.min(Math.max(i0 + di, 0), W - 1), j);
                    if (v === v) { sum += w * v; wsum += w; }
                }
            }
            return wsum > 1e-9 ? sum / wsum : NaN;
        };
    }

    /** Linear-interpolated percentile, like numpy.percentile. */
    function percentile(sorted, p) {
        const pos = (p / 100) * (sorted.length - 1);
        const lo = Math.floor(pos), hi = Math.min(lo + 1, sorted.length - 1);
        return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
    }

    /** Bilinear interpolation on a regular grid, clamped to its edges. */
    function gridInterpolator(z, cols, rows, x0, dx, y0, dy) {
        return (x, y) => {
            const fx = Math.min(Math.max((x - x0) / dx, 0), cols - 1);
            const fy = Math.min(Math.max((y - y0) / dy, 0), rows - 1);
            const i = Math.min(Math.floor(fx), cols - 2), j = Math.min(Math.floor(fy), rows - 2);
            const tx = fx - i, ty = fy - j;
            const k = j * cols + i;
            return (z[k] * (1 - tx) + z[k + 1] * tx) * (1 - ty) + (z[k + cols] * (1 - tx) + z[k + cols + 1] * tx) * ty;
        };
    }

    // ---------- Polylines ----------

    function polylineLength(pts) {
        let len = 0;
        for (let i = 2; i < pts.length; i += 2) len += Math.hypot(pts[i] - pts[i - 2], pts[i + 1] - pts[i - 1]);
        return len;
    }

    /** `count` points evenly spaced along the polyline (shapely interpolate at linspace(0, length)). */
    function resampleCount(pts, count) {
        const n = pts.length / 2;
        const cum = new Float64Array(n);
        for (let i = 1; i < n; i++) cum[i] = cum[i - 1] + Math.hypot(pts[2 * i] - pts[2 * i - 2], pts[2 * i + 1] - pts[2 * i - 1]);
        const total = cum[n - 1];
        const out = new Float64Array(count * 2);
        let seg = 1;
        for (let k = 0; k < count; k++) {
            const s = count === 1 ? 0 : total * k / (count - 1);
            while (seg < n - 1 && cum[seg] < s) seg++;
            const span = cum[seg] - cum[seg - 1];
            const t = span > 0 ? Math.min(Math.max((s - cum[seg - 1]) / span, 0), 1) : 0;
            out[2 * k] = pts[2 * seg - 2] + t * (pts[2 * seg] - pts[2 * seg - 2]);
            out[2 * k + 1] = pts[2 * seg - 1] + t * (pts[2 * seg + 1] - pts[2 * seg - 1]);
        }
        return out;
    }

    /** gpx_importer.py resample_line */
    function resampleStep(pts, step) {
        const len = polylineLength(pts);
        return resampleCount(pts, Math.max(2, Math.ceil(len / Math.max(step, 1.0)) + 1));
    }

    /**
     * Gaussian smoothing along the polyline, standard deviation sigma in its units
     * (gpx_importer.py smooth_line): removes GPS noise and rounds the corners.
     * The ends stay in place; sigma <= 0 returns the polyline unchanged.
     */
    function smoothLine(pts, sigma) {
        if (!(sigma > 0) || pts.length < 6) return pts;
        const step = Math.max(sigma / 4, 1);
        const r = resampleStep(pts, step);
        const n = r.length / 2, s = sigma / step, radius = Math.ceil(3 * s);
        const w = Array.from({ length: 2 * radius + 1 }, (_, k) => Math.exp(-0.5 * ((k - radius) / s) ** 2));
        const wsum = w.reduce((a, b) => a + b, 0);
        const out = new Float64Array(r.length);
        for (let i = 0; i < n; i++) {
            let x = 0, y = 0;
            for (let k = -radius; k <= radius; k++) {
                const j = Math.min(Math.max(i + k, 0), n - 1);
                x += w[k + radius] * r[2 * j]; y += w[k + radius] * r[2 * j + 1];
            }
            out[2 * i] = x / wsum; out[2 * i + 1] = y / wsum;
        }
        out.set(r.subarray(0, 2), 0);
        out.set(r.subarray(2 * n - 2), 2 * n - 2);
        return out;
    }

    // ---------- Meshes ----------

    /** Closed solid from a structured grid of surface points (mesh_builder.py make_terrain_mesh). */
    function terrainMesh(xx, yy, zz, rows, cols, flips = null) {
        const n = rows * cols;
        const vertices = new Float32Array(n * 6);
        for (let k = 0; k < n; k++) {
            vertices[3 * k] = vertices[3 * (n + k)] = xx[k];
            vertices[3 * k + 1] = vertices[3 * (n + k) + 1] = yy[k];
            vertices[3 * k + 2] = zz[k];
            vertices[3 * (n + k) + 2] = 0;
        }
        const perimeter = [];
        for (let c = 0; c < cols; c++) perimeter.push(c);
        for (let r = 1; r < rows; r++) perimeter.push(r * cols + cols - 1);
        for (let c = cols - 2; c >= 0; c--) perimeter.push((rows - 1) * cols + c);
        for (let r = rows - 2; r > 0; r--) perimeter.push(r * cols);

        const cells = (rows - 1) * (cols - 1);
        const faces = new Uint32Array((cells * 4 + perimeter.length * 2) * 3);
        let f = 0;
        const tri = (a, b, c) => { faces[f++] = a; faces[f++] = b; faces[f++] = c; };
        for (let r = 0; r < rows - 1; r++) {
            for (let c = 0; c < cols - 1; c++) {
                const a = r * cols + c, b = a + 1, cc = a + cols, d = cc + 1;
                // top; flips[cell] splits the quad along the other diagonal
                if (flips && flips[r * (cols - 1) + c]) { tri(a, b, cc); tri(b, d, cc); } else { tri(a, b, d); tri(a, d, cc); }
                tri(n + a, n + d, n + b); tri(n + a, n + cc, n + d);  // bottom
            }
        }
        for (let k = 0; k < perimeter.length; k++) {
            const v0 = perimeter[k], v1 = perimeter[(k + 1) % perimeter.length];
            tri(n + v0, n + v1, v1); tri(n + v0, v1, v0);    // walls
        }
        return { vertices, faces };
    }

    /**
     * Shell open from below (mesh_builder.py make_shell_mesh): terrain surface on top,
     * cavity ceiling inside, joined by a flat ring at z = 0. Both grids are rows x cols
     * {xx, yy, zz}; the inner perimeter lies inside the outer one.
     */
    function shellMesh(outer, inner, rows, cols, flips = null) {
        const n = rows * cols;
        const per = [];
        for (let c = 0; c < cols; c++) per.push(c);
        for (let r = 1; r < rows; r++) per.push(r * cols + cols - 1);
        for (let c = cols - 2; c >= 0; c--) per.push((rows - 1) * cols + c);
        for (let r = rows - 2; r > 0; r--) per.push(r * cols);
        const p = per.length;

        const vertices = new Float32Array((2 * n + 2 * p) * 3);
        [outer, inner].forEach((g, s) => {
            for (let k = 0; k < n; k++) vertices.set([g.xx[k], g.yy[k], g.zz[k]], 3 * (s * n + k));
            for (let k = 0; k < p; k++) vertices.set([g.xx[per[k]], g.yy[per[k]], 0], 3 * (2 * n + s * p + k));
        });

        const cells = (rows - 1) * (cols - 1);
        const faces = new Uint32Array((cells * 4 + p * 6) * 3);
        let f = 0;
        const tri = (a, b, c) => { faces[f++] = a; faces[f++] = b; faces[f++] = c; };
        for (let r = 0; r < rows - 1; r++) {
            for (let c = 0; c < cols - 1; c++) {
                const a = r * cols + c, b = a + 1, cc = a + cols, d = cc + 1;
                // top; flips[cell] splits the quad along the other diagonal
                if (flips && flips[r * (cols - 1) + c]) { tri(a, b, cc); tri(b, d, cc); } else { tri(a, b, d); tri(a, d, cc); }
                tri(n + a, n + d, n + b); tri(n + a, n + cc, n + d);  // cavity ceiling
            }
        }
        for (let k = 0; k < p; k++) {
            const k1 = (k + 1) % p;
            const ob = 2 * n + k, ob1 = 2 * n + k1, ib = 2 * n + p + k, ib1 = 2 * n + p + k1;
            tri(ob, ob1, per[k1]); tri(ob, per[k1], per[k]);              // outer wall
            tri(ib, n + per[k1], ib1); tri(ib, n + per[k], n + per[k1]);  // inner wall
            tri(ob, ib1, ob1); tri(ob, ib, ib1);                          // bottom ring
        }
        return { vertices, faces };
    }

    /** Surface `t` below the height field z (erosion by a ball, mesh_builder.py offset_below). */
    function offsetBelow(z, rows, cols, dx, dy, t) {
        const ki = Math.floor(t / dy), kj = Math.floor(t / dx);
        const offsets = [];
        for (let di = -ki; di <= ki; di++) {
            for (let dj = -kj; dj <= kj; dj++) {
                const d2 = (di * dy) ** 2 + (dj * dx) ** 2;
                if (d2 < t * t) offsets.push([di, dj, Math.sqrt(t * t - d2)]);
            }
        }
        const out = new Float64Array(z.length);
        for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
                let m = z[r * cols + c] - t;
                for (const [di, dj, h] of offsets) {
                    const rr = Math.min(Math.max(r + di, 0), rows - 1);
                    const cc = Math.min(Math.max(c + dj, 0), cols - 1);
                    const v = z[rr * cols + cc] - h;
                    if (v < m) m = v;
                }
                out[r * cols + c] = m;
            }
        }
        return out;
    }

    /**
     * Corridor of width widthMm around the track as overlapping CCW polygons: one quad
     * per segment and one regular polygon per vertex (round joins). Their union is the
     * corridor (mesh_builder.py corridor_polygons).
     */
    function corridorPolygons(track, widthMm, joinSegments = 8) {
        const r = widthMm / 2, polys = [];
        for (let s = 2; s < track.length; s += 2) {
            const ax = track[s - 2], ay = track[s - 1], bx = track[s], by = track[s + 1];
            const len = Math.hypot(bx - ax, by - ay);
            if (len < 1e-9) continue;
            const nx = -(by - ay) * r / len, ny = (bx - ax) * r / len;
            polys.push([[ax - nx, ay - ny], [bx - nx, by - ny], [bx + nx, by + ny], [ax + nx, ay + ny]]);
        }
        for (let s = 0; s < track.length; s += 2) {
            const poly = [];
            for (let k = 0; k < joinSegments; k++) {
                const t = 2 * Math.PI * k / joinSegments;
                poly.push([track[s] + r * Math.cos(t), track[s + 1] + r * Math.sin(t)]);
            }
            polys.push(poly);
        }
        return polys;
    }

    /**
     * Vertical slot through the whole body along the track (mesh_builder.py cut_route):
     * boolean difference with the corridor extruded over the full height. The result is
     * still a closed solid. `wasm` is the initialised Manifold module.
     */
    function cutRoute(body, tracks, widthMm, wasm) {
        const { Manifold, Mesh, CrossSection } = wasm;
        let z0 = Infinity, z1 = -Infinity;
        for (let k = 2; k < body.vertices.length; k += 3) {
            if (body.vertices[k] < z0) z0 = body.vertices[k];
            if (body.vertices[k] > z1) z1 = body.vertices[k];
        }
        const owned = [];  // WebAssembly objects must be freed explicitly
        const keep = o => { owned.push(o); return o; };
        try {
            const section = keep(new CrossSection(tracks.flatMap(t => corridorPolygons(t, widthMm))));
            const cutter = keep(keep(Manifold.extrude(section, z1 - z0 + 2)).translate([0, 0, z0 - 1]));
            const solid = keep(new Manifold(new Mesh({ numProp: 3, vertProperties: body.vertices, triVerts: body.faces })));
            const mesh = keep(solid.subtract(cutter)).getMesh();
            const np = mesh.numProp, nv = mesh.vertProperties.length / np;
            const vertices = new Float32Array(nv * 3);
            for (let i = 0; i < nv; i++) vertices.set(mesh.vertProperties.subarray(i * np, i * np + 3), 3 * i);
            return { vertices, faces: Uint32Array.from(mesh.triVerts) };
        } finally {
            owned.forEach(o => o.delete());
        }
    }

    /**
     * Pieces of the polyline whose segments come within `pad` of the box [x0, x1] x [y0, y1],
     * as separate polylines (a track can cross the box several times).
     */
    function clipRuns(track, x0, y0, x1, y1, pad) {
        const runs = [];
        let run = null;
        for (let s = 2; s < track.length; s += 2) {
            const ax = track[s - 2], ay = track[s - 1], bx = track[s], by = track[s + 1];
            const near = Math.max(ax, bx) >= x0 - pad && Math.min(ax, bx) <= x1 + pad
                && Math.max(ay, by) >= y0 - pad && Math.min(ay, by) <= y1 + pad;
            if (!near) { run = null; continue; }
            if (!run) { run = [ax, ay]; runs.push(run); }
            run.push(bx, by);
        }
        return runs.map(r => Float64Array.from(r));
    }

    /** Concatenate bodies into one { vertices, faces } (null if none). */
    function mergeBodies(bodies) {
        if (!bodies.length) return null;
        const nv = bodies.reduce((s, b) => s + b.vertices.length, 0);
        const nf = bodies.reduce((s, b) => s + b.faces.length, 0);
        const vertices = new Float32Array(nv), faces = new Uint32Array(nf);
        let ov = 0, of = 0;
        for (const b of bodies) {
            vertices.set(b.vertices, ov);
            for (let k = 0; k < b.faces.length; k++) faces[of + k] = b.faces[k] + ov / 3;
            ov += b.vertices.length;
            of += b.faces.length;
        }
        return { vertices, faces };
    }

    /** Number of connected pieces in a body without unused vertices (union-find over its triangles). */
    function countPieces(body) {
        const parent = Int32Array.from({ length: body.vertices.length / 3 }, (_, i) => i);
        const find = a => {
            while (parent[a] !== a) a = parent[a] = parent[parent[a]];
            return a;
        };
        const f = body.faces;
        for (let t = 0; t < f.length; t += 3) {
            const a = find(f[t]), b = find(f[t + 1]), c = find(f[t + 2]);
            parent[b] = a;
            parent[c] = a;
        }
        let pieces = 0;
        for (let v = 0; v < parent.length; v++) if (parent[v] === v) pieces++;
        return pieces;
    }

    /** Clear the cells of a rows x cols grid that lie within d of the polyline. */
    function clearNear(mask, track, rows, cols, x0, dx, y0, dy, d) {
        for (let s = 2; s < track.length; s += 2) {
            const ax = track[s - 2], ay = track[s - 1], bx = track[s], by = track[s + 1];
            const ux = bx - ax, uy = by - ay, len2 = ux * ux + uy * uy;
            const c0 = Math.max(0, Math.floor((Math.min(ax, bx) - d - x0) / dx));
            const c1 = Math.min(cols - 1, Math.ceil((Math.max(ax, bx) + d - x0) / dx));
            const r0 = Math.max(0, Math.floor((Math.min(ay, by) - d - y0) / dy));
            const r1 = Math.min(rows - 1, Math.ceil((Math.max(ay, by) + d - y0) / dy));
            for (let j = r0; j <= r1; j++) {
                for (let i = c0; i <= c1; i++) {
                    const px = x0 + i * dx - ax, py = y0 + j * dy - ay;
                    const t = len2 > 0 ? Math.min(Math.max((px * ux + py * uy) / len2, 0), 1) : 0;
                    if (Math.hypot(px - t * ux, py - t * uy) < d) mask[j * cols + i] = 0;
                }
            }
        }
    }

    /**
     * Pillar centres (mesh_builder.py pillar_positions): lattice points of spacing
     * `spacing` in allowed cells, plus one pillar in every connected allowed region the
     * lattice misses, so each island the cut leaves stands on at least one pillar.
     */
    function pillarPositions(allowed, rows, cols, x0, dx, y0, dy, spacing) {
        const labels = new Int32Array(rows * cols);
        let count = 0;
        for (let k = 0; k < labels.length; k++) {
            if (!allowed[k] || labels[k]) continue;
            labels[k] = ++count;
            const stack = [k];
            while (stack.length) {
                const c = stack.pop(), i = c % cols, j = (c - i) / cols;
                for (const [ni, nj] of [[i - 1, j], [i + 1, j], [i, j - 1], [i, j + 1]]) {
                    if (ni < 0 || nj < 0 || ni >= cols || nj >= rows) continue;
                    const m = nj * cols + ni;
                    if (allowed[m] && !labels[m]) { labels[m] = count; stack.push(m); }
                }
            }
        }
        const picks = [], covered = new Uint8Array(count + 1);
        if (spacing > 0) {
            for (let y = y0 + spacing / 2; y < y0 + (rows - 1) * dy; y += spacing) {
                for (let x = x0 + spacing / 2; x < x0 + (cols - 1) * dx; x += spacing) {
                    const i = Math.round((x - x0) / dx), j = Math.round((y - y0) / dy);
                    const label = labels[j * cols + i];
                    if (label) { picks.push([x0 + i * dx, y0 + j * dy]); covered[label] = 1; }
                }
            }
        }
        // Regions the lattice missed: the cell closest to the region's centre
        const si = new Float64Array(count + 1), sj = new Float64Array(count + 1), sn = new Float64Array(count + 1);
        for (let k = 0; k < labels.length; k++) {
            const label = labels[k];
            if (label && !covered[label]) { si[label] += k % cols; sj[label] += Math.floor(k / cols); sn[label]++; }
        }
        const best = new Float64Array(count + 1).fill(Infinity), bestK = new Int32Array(count + 1);
        for (let k = 0; k < labels.length; k++) {
            const label = labels[k];
            if (!label || covered[label]) continue;
            const d = (k % cols - si[label] / sn[label]) ** 2 + (Math.floor(k / cols) - sj[label] / sn[label]) ** 2;
            if (d < best[label]) { best[label] = d; bestK[label] = k; }
        }
        for (let label = 1; label <= count; label++) {
            if (!covered[label]) picks.push([x0 + (bestK[label] % cols) * dx, y0 + Math.floor(bestK[label] / cols) * dy]);
        }
        return picks;
    }

    /** Closed vertical cylinder from z = 0 to top. */
    function cylinderMesh(cx, cy, r, top, segments = 16) {
        const vertices = new Float32Array((2 * segments + 2) * 3);
        for (let k = 0; k < segments; k++) {
            const t = 2 * Math.PI * k / segments, x = cx + r * Math.cos(t), y = cy + r * Math.sin(t);
            vertices.set([x, y, 0], 3 * k);
            vertices.set([x, y, top], 3 * (segments + k));
        }
        const bc = 2 * segments, tc = bc + 1;
        vertices.set([cx, cy, 0], 3 * bc);
        vertices.set([cx, cy, top], 3 * tc);
        const faces = new Uint32Array(segments * 4 * 3);
        let f = 0;
        const tri = (a, b, c) => { faces[f++] = a; faces[f++] = b; faces[f++] = c; };
        for (let i = 0; i < segments; i++) {
            const j = (i + 1) % segments, ti = segments + i, tj = segments + j;
            tri(i, j, tj); tri(i, tj, ti);  // side
            tri(bc, j, i);                  // bottom
            tri(tc, ti, tj);                // top
        }
        return { vertices, faces };
    }

    // ---------- Low poly ----------

    /** Deterministic pseudo-random number in [0, 1) for grid node (i, j). */
    function hash01(i, j, k) {
        let h = (i * 374761393 + j * 668265263 + k * 1442695041) | 0;
        h = Math.imul(h ^ (h >>> 13), 1274126177);
        return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    }

    /** Wrap a (s, t) -> (x, y) placement so interior nodes of a rows x cols grid move randomly. */
    function jittered(place, rows, cols) {
        return (s, t) => {
            const i = Math.round(s * (cols - 1)), j = Math.round(t * (rows - 1));
            if (i === 0 || j === 0 || i === cols - 1 || j === rows - 1) return place(s, t);
            return place(s + (hash01(i, j, 1) - 0.5) * 2 * LOWPOLY_JITTER / (cols - 1),
                         t + (hash01(i, j, 2) - 0.5) * 2 * LOWPOLY_JITTER / (rows - 1));
        };
    }

    /**
     * For each quad of the surface grid, 1 if it should be split along the b-c diagonal:
     * the diagonal whose midpoint is closer to the true height at the quad centre, so
     * the facets follow ridges and valleys.
     */
    function chooseDiagonals(g, rows, cols, heightAt) {
        const flips = new Uint8Array((rows - 1) * (cols - 1));
        for (let r = 0; r < rows - 1; r++) {
            for (let c = 0; c < cols - 1; c++) {
                const a = r * cols + c, b = a + 1, cc = a + cols, d = cc + 1;
                const h = heightAt((g.xx[a] + g.xx[b] + g.xx[cc] + g.xx[d]) / 4, (g.yy[a] + g.yy[b] + g.yy[cc] + g.yy[d]) / 4);
                flips[r * (cols - 1) + c] = Math.abs((g.zz[b] + g.zz[cc]) / 2 - h) < Math.abs((g.zz[a] + g.zz[d]) / 2 - h) ? 1 : 0;
            }
        }
        return flips;
    }

    /** Write the height of the triangulated surface g into the regular grid z (nodes it covers). */
    function rasterizeSurface(g, flips, rows, cols, z, zCols, zRows, x0, dx, y0, dy) {
        const triangle = (p, q, w) => {
            const ax = g.xx[p], ay = g.yy[p], bx = g.xx[q], by = g.yy[q], cx = g.xx[w], cy = g.yy[w];
            const det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy);
            if (Math.abs(det) < 1e-12) return;
            const i0 = Math.max(0, Math.ceil((Math.min(ax, bx, cx) - x0) / dx)), i1 = Math.min(zCols - 1, Math.floor((Math.max(ax, bx, cx) - x0) / dx));
            const j0 = Math.max(0, Math.ceil((Math.min(ay, by, cy) - y0) / dy)), j1 = Math.min(zRows - 1, Math.floor((Math.max(ay, by, cy) - y0) / dy));
            for (let j = j0; j <= j1; j++) {
                const y = y0 + j * dy;
                for (let i = i0; i <= i1; i++) {
                    const x = x0 + i * dx;
                    const l1 = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / det;
                    const l2 = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / det;
                    const l3 = 1 - l1 - l2;
                    if (l1 >= -1e-9 && l2 >= -1e-9 && l3 >= -1e-9) z[j * zCols + i] = l1 * g.zz[p] + l2 * g.zz[q] + l3 * g.zz[w];
                }
            }
        };
        for (let r = 0; r < rows - 1; r++) {
            for (let c = 0; c < cols - 1; c++) {
                const a = r * cols + c, b = a + 1, cc = a + cols, d = cc + 1;
                if (flips[r * (cols - 1) + c]) { triangle(a, b, cc); triangle(b, d, cc); } else { triangle(a, b, d); triangle(a, d, cc); }
            }
        }
    }

    /** Minimum of z over a (2 ri + 1) x (2 rj + 1) window around each node (separable). */
    function minFilter(z, rows, cols, ri, rj) {
        const tmp = new Float64Array(z.length), out = new Float64Array(z.length);
        for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
                let m = Infinity;
                for (let k = Math.max(0, c - rj); k <= Math.min(cols - 1, c + rj); k++) m = Math.min(m, z[r * cols + k]);
                tmp[r * cols + c] = m;
            }
        }
        for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
                let m = Infinity;
                for (let k = Math.max(0, r - ri); k <= Math.min(rows - 1, r + ri); k++) m = Math.min(m, tmp[k * cols + c]);
                out[r * cols + c] = m;
            }
        }
        return out;
    }

    function rectLoop(x0, y0, x1, y1) {
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    }

    function circleLoop(cx, cy, r, segments = 256) {
        const loop = [];
        for (let k = 0; k < segments; k++) {
            const t = 2 * Math.PI * k / segments;
            loop.push([cx + r * Math.cos(t), cy + r * Math.sin(t)]);
        }
        return loop;
    }

    /** Closed ring prism between two matching CCW loops, z = 0 to zTop (make_frame_mesh). */
    function frameMesh(outer, inner, zTop) {
        const k = outer.length;
        const vertices = new Float32Array(k * 12);
        [[outer, 0], [outer, zTop], [inner, 0], [inner, zTop]].forEach(([loop, z], layer) => {
            loop.forEach(([x, y], i) => vertices.set([x, y, z], 3 * (layer * k + i)));
        });
        const faces = new Uint32Array(k * 8 * 3);
        let f = 0;
        const tri = (a, b, c) => { faces[f++] = a; faces[f++] = b; faces[f++] = c; };
        const ob = 0, ot = k, ib = 2 * k, it = 3 * k;
        for (let i = 0; i < k; i++) {
            const j = (i + 1) % k;
            tri(ob + i, ob + j, ot + j); tri(ob + i, ot + j, ot + i);  // outside
            tri(ib + i, it + j, ib + j); tri(ib + i, it + i, it + j);  // inside
            tri(ot + i, ot + j, it + j); tri(ot + i, it + j, it + i);  // top
            tri(ob + i, ib + j, ob + j); tri(ob + i, ib + i, ib + j);  // bottom
        }
        return { vertices, faces };
    }

    /**
     * Closed solid swept along the track, centred on the terrain surface
     * (mesh_builder.py build_route_mesh). "round": cylinder of diameter width;
     * "rect": box width x height. Ends are capped.
     */
    function routeMesh(track, zAt, cellMm, widthMm, heightMm, profileName, circleSegments = 16) {
        const spacing = Math.max(cellMm * 0.45, 0.15);
        const pts = resampleCount(track, Math.max(2, Math.ceil(polylineLength(track) / spacing) + 1));
        const n = pts.length / 2;

        let profile, halfH;
        if (profileName === 'round') {
            const r = widthMm / 2;
            profile = [];
            for (let k = 0; k < circleSegments; k++) {
                const t = 2 * Math.PI * k / circleSegments;
                profile.push([r * Math.cos(t), r * Math.sin(t)]);
            }
            halfH = r;
        } else {
            const w = widthMm / 2, h = heightMm / 2;
            profile = [[w, -h], [w, h], [-w, h], [-w, -h]];
            halfH = h;
        }
        const k = profile.length;

        const vertices = new Float32Array((n * k + 2) * 3);
        const zc = new Float64Array(n);
        for (let i = 0; i < n; i++) {
            // The route's underside must not go below the plate (z = 0)
            zc[i] = Math.max(zAt(pts[2 * i], pts[2 * i + 1]), halfH);
            // Horizontal tangent (numpy.gradient: centred inside, one-sided at the ends)
            const a = Math.max(i - 1, 0), b = Math.min(i + 1, n - 1);
            let tx = pts[2 * b] - pts[2 * a], ty = pts[2 * b + 1] - pts[2 * a + 1];
            const len = Math.hypot(tx, ty);
            if (len > 1e-12) { tx /= len; ty /= len; } else { tx = 1; ty = 0; }
            const px = -ty, py = tx;  // left perpendicular
            for (let j = 0; j < k; j++) {
                const o = 3 * (i * k + j);
                vertices[o] = pts[2 * i] + profile[j][0] * px;
                vertices[o + 1] = pts[2 * i + 1] + profile[j][0] * py;
                vertices[o + 2] = zc[i] + profile[j][1];
            }
        }
        const startC = n * k, endC = n * k + 1;
        vertices.set([pts[0], pts[1], zc[0]], 3 * startC);
        vertices.set([pts[2 * n - 2], pts[2 * n - 1], zc[n - 1]], 3 * endC);

        // (perp, z, tangent) is right-handed: with a CCW profile, (a, b, c) faces outward
        const faces = new Uint32Array(((n - 1) * k * 2 + 2 * k) * 3);
        let f = 0;
        const tri = (a, b, c) => { faces[f++] = a; faces[f++] = b; faces[f++] = c; };
        for (let i = 0; i < n - 1; i++) {
            for (let j = 0; j < k; j++) {
                const a = i * k + j, b = i * k + (j + 1) % k;
                tri(a, b, a + k); tri(b, b + k, a + k);
            }
        }
        const last = (n - 1) * k;
        for (let j = 0; j < k; j++) {
            const jn = (j + 1) % k;
            tri(startC, jn, j);
            tri(endC, last + j, last + jn);
        }
        return { vertices, faces };
    }

    // ---------- Model ----------

    /**
     * Build the model bodies (web/server.py build_model).
     *
     * @param lonlat Float64Array, interleaved lon, lat (WGS84)
     * @param dem    { data, width, height, originX, originY, resX, resY, nodata, crs, bounds }
     * @param params same keys as the Python server's parameters
     * @param maxGrid cells along the longest side
     * @param wasm   initialised Manifold module, needed only when params.route_mode is 'cut'
     * @param detail optional { center: [x, y] mm or null, size: mm }: build only a square patch of
     *               the terrain (solid block, no frame) at this grid, for the full-resolution inset
     * @returns { terrain, route, frame, pillars, width, height, pieces } with { vertices, faces } bodies
     *          (route/frame/pillars may be null); pieces = connected pieces of the terrain.
     *          With detail: { terrain, route, center }.
     */
    function buildModel(lonlat, dem, params, maxGrid, wasm, detail = null) {
        const geographic = /\+proj=longlat\b/.test(dem.crs);
        const llToDem = converter(WGS84, dem.crs);
        const n = lonlat.length / 2;

        // Metric CRS: the DEM's own if projected, else the local UTM zone
        const target = geographic ? localUtm(lonlat) : dem.crs;
        const llToTarget = converter(WGS84, target);
        const targetToDem = converter(target, dem.crs);
        const demM = geographic ? footprintBounds(dem, converter(dem.crs, target)) : dem.bounds;

        const xy = new Float64Array(2 * n);
        for (let i = 0; i < n; i++) {
            const [x, y] = llToTarget([lonlat[2 * i], lonlat[2 * i + 1]]);
            xy[2 * i] = x; xy[2 * i + 1] = y;
        }

        const maxDim = params.max_dimension_mm;
        const fw = params.frame_width_mm;
        const round = params.model_shape === 'round';
        let width, height, bounds;

        if (round) {
            width = height = maxDim;
            let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
            for (let i = 0; i < n; i++) {
                x0 = Math.min(x0, xy[2 * i]); x1 = Math.max(x1, xy[2 * i]);
                y0 = Math.min(y0, xy[2 * i + 1]); y1 = Math.max(y1, xy[2 * i + 1]);
            }
            const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
            let rMax = 0;
            for (let i = 0; i < n; i++) rMax = Math.max(rMax, Math.hypot(xy[2 * i] - cx, xy[2 * i + 1] - cy));
            const r = rMax + params.margin_km * 1000;
            bounds = [cx - r, cy - r, cx + r, cy + r];
        } else {
            const aspect = (demM.right - demM.left) / (demM.top - demM.bottom);
            if (aspect >= 1) { width = maxDim; height = maxDim / aspect; }
            else { width = maxDim * aspect; height = maxDim; }
        }

        const innerW = width - 2 * fw, innerH = height - 2 * fw;
        if (Math.min(innerW, innerH) < 10) throw new Error('Frame is too wide for the model size');
        if (!round) bounds = computeBounds(xy, params.margin_km, innerW / innerH);

        // Terrain occupies the inner area [fw, size - fw]. Low poly: the grid sets the facets,
        // which are laid over a finer elevation grid.
        const lowpoly = params.surface_style === 'lowpoly' && !detail;
        const [cols, rows] = gridDimensions(innerW, innerH, lowpoly ? Math.max(maxGrid, LOWPOLY_SAMPLE_GRID) : maxGrid);
        const dxMm = innerW / (cols - 1), dyMm = innerH / (rows - 1);
        const mmPerM = innerW / (bounds[2] - bounds[0]);

        const smoothXy = smoothLine(xy, params.route_smooth_m);
        const trackMm = new Float64Array(smoothXy.length);
        for (let i = 0; i < smoothXy.length; i += 2) {
            trackMm[i] = (smoothXy[i] - bounds[0]) * mmPerM + fw;
            trackMm[i + 1] = (smoothXy[i + 1] - bounds[1]) * mmPerM + fw;
        }
        const routePts = resampleStep(trackMm, params.route_sample_step_m * mmPerM);
        const hasRoute = routePts.length >= 4 && params.route_width_mm > 0 && params.route_height_mm > 0;
        const cut = params.route_mode === 'cut';
        const hollow = params.shell_mode === 'hollow';
        const shell = params.shell_mm;

        // Elevations of the window [c0, c1] x [r0, r1] of a gc x gr grid over the terrain;
        // row 0 is the south edge, as in the mesh (y grows northward).
        // Cells without DEM data (nodata or outside the DEM) get altitude 0.
        const sample = demSampler(dem);
        const elevations = (gc, gr, c0, c1, r0, r1) => {
            const w = c1 - c0 + 1, out = new Float64Array(w * (r1 - r0 + 1));
            for (let j = r0; j <= r1; j++) {
                const y = bounds[1] + (bounds[3] - bounds[1]) * j / (gr - 1);
                for (let i = c0; i <= c1; i++) {
                    const x = bounds[0] + (bounds[2] - bounds[0]) * i / (gc - 1);
                    const [dx, dy] = targetToDem([x, y]);
                    const v = sample(dx, dy);
                    out[(j - r0) * w + (i - c0)] = v === v ? v : 0;
                }
            }
            return out;
        };

        // Relief scaling from the whole terrain. A detail patch takes it from a coarse
        // grid, so only the patch is sampled at full resolution.
        const [sc, sr] = detail ? gridDimensions(innerW, innerH, Math.min(maxGrid, DETAIL_STATS_GRID)) : [cols, rows];
        const elev = elevations(sc, sr, 0, sc - 1, 0, sr - 1);
        const land = elev.filter(e => e > params.sea_level_m);
        if (!land.length) throw new Error('No land elevations found');
        const sorted = land.sort();
        const zmin = Math.min(sorted[0], params.sea_level_m);
        let zmax = percentile(sorted, 99.7);
        if (zmax <= zmin) zmax = zmin + 1;

        // Sea flattened to the base, land scaled to the model's relief
        const reliefMax = params.relief_mm * params.vertical_exaggeration;
        const toModel = e => params.base_mm + (e <= params.sea_level_m ? 0
            : Math.min(Math.max((e - zmin) * reliefMax / (zmax - zmin), 0), reliefMax));

        if (detail) {
            // Square patch at full resolution around detail.center (default: middle of the track)
            const mid = Math.floor(routePts.length / 4) * 2;
            const [cx, cy] = detail.center || (routePts.length ? [routePts[mid], routePts[mid + 1]] : [width / 2, height / 2]);
            const half = detail.size / 2;
            const clampIndex = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
            const c0 = clampIndex(Math.floor((cx - half - fw) / dxMm), 0, cols - 2);
            const c1 = clampIndex(Math.ceil((cx + half - fw) / dxMm), c0 + 1, cols - 1);
            const r0 = clampIndex(Math.floor((cy - half - fw) / dyMm), 0, rows - 2);
            const r1 = clampIndex(Math.ceil((cy + half - fw) / dyMm), r0 + 1, rows - 1);
            const w = c1 - c0 + 1, h = r1 - r0 + 1;
            const zw = elevations(cols, rows, c0, c1, r0, r1).map(toModel);
            const x0 = fw + c0 * dxMm, y0 = fw + r0 * dyMm;
            const xx = new Float64Array(w * h), yy = new Float64Array(w * h);
            for (let j = 0; j < h; j++) {
                for (let i = 0; i < w; i++) { xx[j * w + i] = x0 + i * dxMm; yy[j * w + i] = y0 + j * dyMm; }
            }
            let terrain = terrainMesh(xx, yy, zw, h, w);
            let route = null;
            const runs = hasRoute ? clipRuns(routePts, x0, y0, x0 + (w - 1) * dxMm, y0 + (h - 1) * dyMm, params.route_width_mm) : [];
            if (runs.length && cut) {
                terrain = cutRoute(terrain, runs, params.route_width_mm, wasm);
            } else if (runs.length) {
                const zAt = gridInterpolator(zw, w, h, x0, dxMm, y0, dyMm);
                route = mergeBodies(runs.map(run => routeMesh(run, zAt, Math.min(dxMm, dyMm),
                    params.route_width_mm, params.route_height_mm, params.route_profile)));
            }
            return { terrain, route, center: [cx, cy] };
        }
        const z = elev.map(toModel);
        const zAt = gridInterpolator(z, cols, rows, fw, dxMm, fw, dyMm);

        // Surface grid {xx, yy, zz}: square mapped onto a disc (elliptical mapping,
        // mesh_builder.py disc_grid) or the rectangle [x0, x1] x [y0, y1]
        const surface = (gRows, gCols, place, heightAt) => {
            const m = gRows * gCols;
            const g = { xx: new Float64Array(m), yy: new Float64Array(m), zz: new Float64Array(m) };
            for (let j = 0; j < gRows; j++) {
                for (let i = 0; i < gCols; i++) {
                    const k = j * gCols + i;
                    [g.xx[k], g.yy[k]] = place(i / (gCols - 1), j / (gRows - 1));
                    g.zz[k] = heightAt(g.xx[k], g.yy[k]);
                }
            }
            return g;
        };
        const discPlace = r => (s, t) => {
            const c = maxDim / 2, u = 2 * s - 1, v = 2 * t - 1;
            return [c + r * u * Math.sqrt(1 - v * v / 2), c + r * v * Math.sqrt(1 - u * u / 2)];
        };
        const rectPlace = d => (s, t) => [fw + d + s * (innerW - 2 * d), fw + d + t * (innerH - 2 * d)];
        const place = d => round ? discPlace(innerW / 2 - d) : rectPlace(d);

        let gRows, gCols, outer, flips = null;
        if (lowpoly) {
            // Big facets with randomly shifted corners, each quad split along the diagonal that
            // follows the relief. The elevation grid then takes the facets' heights, so the route,
            // the pillars and the hollow shell all follow the faceted surface.
            const [fc, fr] = gridDimensions(innerW, innerH, maxGrid);
            [gRows, gCols] = round ? [fc, fc] : [fr, fc];
            outer = surface(gRows, gCols, jittered(place(0), gRows, gCols), zAt);
            flips = chooseDiagonals(outer, gRows, gCols, zAt);
            rasterizeSurface(outer, flips, gRows, gCols, z, cols, rows, fw, dxMm, fw, dyMm);
        } else {
            [gRows, gCols] = round ? [cols, cols] : [rows, cols];
            outer = surface(gRows, gCols, place(0), zAt);
        }

        let zIn = null;
        if (hollow) {
            if (Math.min(innerW, innerH) < 2 * shell + 5) throw new Error('Shell is too thick for the model size');
            zIn = offsetBelow(z, rows, cols, dxMm, dyMm, shell);
            if (lowpoly) {
                // The cavity ceiling has the facets' coarse grid too: lower each of its nodes to the
                // lowest offset height under the facets around it, so it never rises above the offset
                const cell = Math.max(innerW, innerH) / (Math.max(gRows, gCols) - 1);
                zIn = minFilter(zIn, rows, cols, Math.ceil(cell / dyMm) + 1, Math.ceil(cell / dxMm) + 1);
            }
            for (let k = 0; k < zIn.length; k++) zIn[k] = Math.max(zIn[k], MIN_FLOOR_MM);
        }
        const inAt = zIn && gridInterpolator(zIn, cols, rows, fw, dxMm, fw, dyMm);

        let terrain = hollow
            ? shellMesh(outer, surface(gRows, gCols, place(shell), inAt), gRows, gCols, flips)
            : terrainMesh(outer.xx, outer.yy, outer.zz, gRows, gCols, flips);

        // Slot through the whole terrain along the track: light shines straight through.
        // A track that loops encloses islands, which come out as separate pieces.
        let pieces = 1;
        if (cut && hasRoute) {
            terrain = cutRoute(terrain, [routePts], params.route_width_mm, wasm);
            pieces = countPieces(terrain);
        }

        // Pillars under a hollow terrain, so it (and every island the cut leaves) stands on a
        // flat surface. They avoid the slot and the walls, and reach into the shell.
        let pillars = null;
        const pd = params.pillar_diameter_mm;
        if (hollow && pd > 0) {
            const inset = shell + pd / 2;
            const allowed = new Uint8Array(rows * cols);
            for (let j = 0; j < rows; j++) {
                const y = fw + j * dyMm;
                for (let i = 0; i < cols; i++) {
                    const x = fw + i * dxMm;
                    allowed[j * cols + i] = round
                        ? Math.hypot(x - maxDim / 2, y - maxDim / 2) <= innerW / 2 - inset
                        : x >= fw + inset && x <= fw + innerW - inset && y >= fw + inset && y <= fw + innerH - inset;
                }
            }
            if (cut && hasRoute) clearNear(allowed, routePts, rows, cols, fw, dxMm, fw, dyMm, params.route_width_mm / 2 + pd / 2 + 0.3);
            const centers = pillarPositions(allowed, rows, cols, fw, dxMm, fw, dyMm, params.pillar_spacing_mm);
            pillars = mergeBodies(centers.map(([x, y]) => {
                // Inside the shell over the whole footprint: below the lowest surface point by half the shell
                let zLow = zAt(x, y);
                for (let k = 0; k < 8; k++) zLow = Math.min(zLow, zAt(x + pd / 2 * Math.cos(k * Math.PI / 4), y + pd / 2 * Math.sin(k * Math.PI / 4)));
                return cylinderMesh(x, y, pd / 2, zLow - shell / 2);
            }));
        }

        let route = null;
        if (hasRoute && !cut) {
            route = routeMesh(routePts, zAt, Math.min(dxMm, dyMm),
                params.route_width_mm, params.route_height_mm, params.route_profile);
        }

        let frame = null;
        if (fw > 0) {
            const overlap = Math.min(FRAME_OVERLAP_MM, fw / 2);
            const frameTop = params.base_mm + params.frame_height_mm;
            if (round) {
                const c = maxDim / 2;
                frame = frameMesh(circleLoop(c, c, c), circleLoop(c, c, c - fw - overlap), frameTop);
            } else {
                frame = frameMesh(rectLoop(0, 0, width, height),
                    rectLoop(fw + overlap, fw + overlap, width - fw - overlap, height - fw - overlap), frameTop);
            }
        }

        return { terrain, route, frame, pillars, width, height, pieces };
    }

    // ---------- Checks and export ----------

    /**
     * Watertight with consistent winding: every directed edge appears once and
     * its reverse appears exactly once. Also returns the enclosed volume.
     */
    function checkClosed(body) {
        const { vertices: v, faces: f } = body;
        const nv = v.length / 3, ne = f.length;
        const fwd = new Float64Array(ne), rev = new Float64Array(ne);
        let volume = 0;
        for (let t = 0; t < f.length; t += 3) {
            for (let e = 0; e < 3; e++) {
                const a = f[t + e], b = f[t + (e + 1) % 3];
                fwd[t + e] = a * nv + b;
                rev[t + e] = b * nv + a;
            }
            const a = 3 * f[t], b = 3 * f[t + 1], c = 3 * f[t + 2];
            volume += (v[a] * (v[b + 1] * v[c + 2] - v[b + 2] * v[c + 1])
                     - v[a + 1] * (v[b] * v[c + 2] - v[b + 2] * v[c])
                     + v[a + 2] * (v[b] * v[c + 1] - v[b + 1] * v[c])) / 6;
        }
        fwd.sort(); rev.sort();
        let watertight = true;
        for (let k = 0; k < ne; k++) {
            if (fwd[k] !== rev[k] || (k && fwd[k] === fwd[k - 1])) { watertight = false; break; }
        }
        return { watertight, volume };
    }

    /** Binary STL of all bodies. */
    function toStl(bodies) {
        const count = bodies.reduce((s, b) => s + b.faces.length / 3, 0);
        const buffer = new ArrayBuffer(84 + 50 * count);
        const view = new DataView(buffer);
        const header = 'GPX Route Creator relief model';
        for (let i = 0; i < header.length; i++) view.setUint8(i, header.charCodeAt(i));
        view.setUint32(80, count, true);
        let o = 84;
        for (const { vertices: v, faces: f } of bodies) {
            for (let t = 0; t < f.length; t += 3) {
                const a = 3 * f[t], b = 3 * f[t + 1], c = 3 * f[t + 2];
                const ux = v[b] - v[a], uy = v[b + 1] - v[a + 1], uz = v[b + 2] - v[a + 2];
                const wx = v[c] - v[a], wy = v[c + 1] - v[a + 1], wz = v[c + 2] - v[a + 2];
                let nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx;
                const len = Math.hypot(nx, ny, nz) || 1;
                nx /= len; ny /= len; nz /= len;
                for (const val of [nx, ny, nz, v[a], v[a + 1], v[a + 2], v[b], v[b + 1], v[b + 2], v[c], v[c + 1], v[c + 2]]) {
                    view.setFloat32(o, val, true);
                    o += 4;
                }
                view.setUint16(o, 0, true);
                o += 2;
            }
        }
        return buffer;
    }

    return { buildModel, checkClosed, toStl };
})();
