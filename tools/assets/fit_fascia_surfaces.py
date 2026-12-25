"""Fit superficial Z-Anatomy sheets and selected adjacent BodyParts3D muscles.

Run with Python and NumPy. All distances below are in millimetres. The sampling
axes only identify a local cross-section. No new surface is synthesized: the
profile of each original sheet is constrained by the nearest skin and the outer
muscles/bones in that section. Never apply a deformation to an already fitted GLB.
"""
import argparse
import json
import struct
import zipfile
from pathlib import Path

import numpy as np

from local_registration import ROOT, digest

BASELINE = '801869607ea793182db4c8e115c25459fb5ad72c33be0fe882754ee18e733c4d'
# Y, X, Z along the interior of each region, +X on the subject's left.
# Cease sampling where rays leave that limb (groin, fingers, toes).
REGIONS = {
    'leg': (['crural fascia', 'fascia lata'], 17, [
        (40, 84, 84), (115, 79, 62), (210, 84, 63), (350, 80, 60),
        (450, 76, 71), (570, 82, 82), (700, 84, 87), (854, 74, 68), (988, 80, 65)]),
    'arm': (['brachial fascia', 'antebrachial fascia', 'deltoid fascia'], 8, [
        (886, 254, 118), (1025, 228, 86), (1125, 218, 68),
        (1225, 195, 65), (1325, 180, 61), (1418, 160, 62), (1442, 148, 63)]),
    'trunk': (['pectoral fascia', 'investing abdominal fascia'], 8, [
        (860, 0, 70), (1100, 0, 78), (1432, 0, 78)]),
    'hand': (['dorsal fascia of hand'], 5, [
        (772, 270, 167), (814, 269, 150), (856, 263, 135), (898, 254, 117)])
}
STEP = 2
ANGLES = 180
THETA = np.arange(ANGLES) * (2 * np.pi / ANGLES)
DIRECTIONS = np.column_stack([np.cos(THETA), np.sin(THETA)])


class Model:
    def __init__(self, raw):
        length = struct.unpack_from('<I', raw, 12)[0]
        self.doc = json.loads(raw[20:20+length])
        self.binary = bytearray(raw[28+length:])
        self.mesh = {n['name']: self.doc['meshes'][n['mesh']]['primitives'][0]
                     for n in self.doc['nodes']}

    def field(self, key, name):
        primitive = self.mesh[key]
        i = primitive['indices'] if name == 'indices' else primitive['attributes'][name]
        acc = self.doc['accessors'][i]
        view = self.doc['bufferViews'][acc['bufferView']]
        assert not view.get('byteStride')
        dtype = {5126: '<f4', 5125: '<u4', 5123: '<u2'}[acc['componentType']]
        offset = view.get('byteOffset', 0) + acc.get('byteOffset', 0)
        size = acc['count'] * (1 if name == 'indices' else 3)
        return acc, np.frombuffer(self.binary, dtype, size, offset).reshape(-1, 3)

    def triangles(self, keys):
        def triangles(key):
            v = self.field(key, 'POSITION')[1].astype('d') * 1000
            return v[self.field(key, 'indices')[1]]
        return np.concatenate([triangles(k) for k in keys])

    def export(self):
        js = json.dumps(self.doc, ensure_ascii=False, separators=(',', ':')).encode()
        js += b' ' * (-len(js) % 4)
        size = len(self.binary)
        header = struct.pack('<4sIII4s', b'glTF', 2, 28+len(js)+size, len(js), b'JSON')
        return header + js + struct.pack('<I4s', size, b'BIN\0') + self.binary


def slices(tris, heights):
    """Return horizontal segments per slice. Half-open spans avoid double hits."""
    lo = np.searchsorted(heights, tris[:, :, 1].min(axis=1))
    hi = np.searchsorted(heights, tris[:, :, 1].max(axis=1))
    count = hi-lo
    indices = np.repeat(np.arange(len(lo)), count)
    start = np.cumsum(count)-count
    row = lo[indices]+np.arange(len(indices))-start[indices]
    order = np.argsort(row)
    rows = np.searchsorted(row[order], np.arange(len(heights)+1))
    sorted_tri = np.take_along_axis(tris, np.argsort(tris[:, :, 1])[:, :, None], axis=1)
    for i, y in enumerate(heights):
        a, b, c = sorted_tri[indices[order[rows[i]:rows[i+1]]]].transpose(1, 0, 2)
        def at(p, q):
            t = (y-p[:, 1]) / (q[:, 1]-p[:, 1])
            return (p+(q-p)*t[:, None])[:, [0, 2]]
        low = (y < b[:, 1])[:, None]
        yield at(a, c), at(np.where(low, a, b), np.where(low, b, c))


def radii(segments, center, limit=None, skin=False):
    """Intersect radial half-lines with edges; skip neighbouring limbs beyond the skin."""
    a, b = (p-center for p in segments)
    cross_a = a[:, 0, None]*DIRECTIONS[:, 1] - a[:, 1, None]*DIRECTIONS[:, 0]
    cross_b = b[:, 0, None]*DIRECTIONS[:, 1] - b[:, 1, None]*DIRECTIONS[:, 0]
    i, j = np.nonzero((cross_a < 0) != (cross_b < 0))
    fraction = cross_a[i, j] / (cross_a[i, j]-cross_b[i, j])
    r = ((a[i]+fraction[:, None]*(b[i]-a[i])) * DIRECTIONS[j]).sum(axis=1)
    ok = r > 0
    if limit is not None:
        ok &= r <= limit[j] + 1
    result = np.full(ANGLES, np.inf if skin else 0.)
    (np.minimum if skin else np.maximum).at(result, j[ok], r[ok])
    if skin:
        # FJ2810 is a shell. Resolve its outer wall only if it follows the
        # nearest hit closely. Never take the far wall of a neighbouring limb.
        wall = ok & (r <= result[j]+3.2)
        np.maximum.at(result, j[wall], r[wall])
    return result


def smooth(values, rounds):
    for _ in range(rounds):
        v = np.pad(values, ((1, 1), (0, 0)), mode='edge')
        v = (v[:-2]+2*v[1:-1]+v[2:]) * .25
        values = (np.roll(v, -1, 1)+2*v+np.roll(v, 1, 1)) * .25
    return values


def deformation(skin, deep, fascia, region, sign):
    _, cap, controls = REGIONS[region]
    y0, cx, cz = np.array(controls).T
    heights = np.arange(y0[0], y0[-1]+1, STEP, dtype=float)
    def centers(y):
        return np.column_stack([sign*np.interp(y, y0, cx), np.interp(y, y0, cz)])
    grid = np.zeros((len(heights), ANGLES))
    weight = np.zeros_like(grid)
    clearance = np.full_like(grid, np.inf)
    for row, (center, s, m, f) in enumerate(zip(centers(heights), slices(skin, heights),
                                             slices(deep, heights), slices(fascia, heights))):
        envelope = radii(s, center, skin=True)
        shell = radii(f, center, envelope)
        inside = radii(m, center, envelope)
        space = envelope-shell
        valid = (shell > 14) & (space < 30) & (inside > 0)
        move = np.clip(inside+2.15-shell, 0., np.clip(space-1.05, 0., cap))
        clearance[row, valid] = np.maximum(-1., space[valid]-.75)/shell[valid]
        # Scale the whole radial column, preserving the order of folds of the same sheet.
        grid[row, valid] = (move[valid] / shell[valid]).clip(0., .40)
        weight[row, valid] = 1.
    # Average in height and wrap at the angular seam. Taper near open sheet boundaries.
    ratio = smooth(grid, 4) / np.maximum(.30, smooth(weight, 4))
    # Neighbour averaging must not move a close-fitting sheet through skin.
    ratio = np.minimum(ratio, clearance)
    ratio *= np.clip(np.minimum(heights-heights.min(), heights.max()-heights)/20., 0, 1)[:, None]
    def apply(points):
        y = points[:, 1]
        local = points[:, [0, 2]]-centers(y)
        u = np.arctan2(local[:, 1], local[:, 0]) * (ANGLES/(2*np.pi))
        v = ((y-heights[0])/STEP).clip(0, len(heights)-1)
        i = np.floor(v).astype(int).clip(0, len(heights)-2)
        j = np.floor(u).astype(int) % ANGLES
        def interp(row):
            return ratio[row, j]*(1-u%1)+ratio[row, (j+1)%ANGLES]*(u%1)
        scaled = interp(i)*(1-(v-i))+interp(i+1)*(v-i)
        if region == 'leg':
            # Above the thigh there is no separating skin between legs. Avoid
            # moving the medial rim toward the neighbouring hip or perineum.
            scaled *= 1-np.clip((y-775)/50, 0, 1)*np.clip((50-sign*points[:, 0])/40, 0, 1)
        out = points.copy()
        out[:, [0, 2]] += scaled[:, None]*local
        return out
    return apply


def preserve_winding(points, fitted, triangles):
    """A curved map can turn over very thin faces after linear interpolation.

    On those faces, interpolate the displacement of the middle vertex from the
    longest edge. Keep shared vertices shared, then validate *all* faces again.
    """
    def face_vectors(p):
        a, b, c = p[triangles].transpose(1, 0, 2)
        return np.cross(b-a, c-a)
    original = face_vectors(points)
    for _ in range(5):
        changed = face_vectors(fitted)
        scale = np.linalg.norm(changed, axis=1)*np.linalg.norm(original, axis=1)
        cosine = (original*changed).sum(axis=1)/np.maximum(scale, 1.e-20)
        bad = triangles[cosine < .25]
        if not len(bad):
            return float(cosine.min())
        for face in bad:
            lengths = np.linalg.norm(np.diff(points[np.r_[face, face[0]]], axis=0), axis=1)
            a, b, mid = np.roll(face, -np.argmax(lengths))
            v = points[b]-points[a]
            u = np.dot(points[mid]-points[a], v)/np.dot(v, v)
            fitted[mid] = points[mid]+(1-u)*(fitted[a]-points[a])+u*(fitted[b]-points[b])
    raise ValueError('Excessive face rotation')


def transform(model, key, mapping, local=False):
    positions = model.field(key, 'POSITION')[1].astype('d')*1000
    normals = model.field(key, 'NORMAL')[1].astype('d')
    triangles = model.field(key, 'indices')[1]
    # Seam vertices with different normals must still share one displacement.
    unique, inv = np.unique(positions, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    fitted = mapping(unique)
    min_cosine = preserve_winding(unique, fitted, inv[triangles])
    vertices = fitted[inv]
    delta = .005
    jac = np.stack([(mapping(positions+d)-mapping(positions-d))/(2*delta)
                    for d in np.eye(3)*delta], axis=2)
    determinant = np.linalg.det(jac)
    if not np.all(determinant > (.4 if local else .8)):
        raise ValueError(('Unsafe local compression', key, determinant.min()))
    initial = normals.copy()
    normals = np.linalg.solve(jac.transpose(0, 2, 1), normals[:, :, None])[:, :, 0]
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    stationary = (positions == vertices).all(axis=1)
    normals[stationary] = initial[stationary]
    return dict(minJacobian=float(determinant.min()), minFaceCosine=min_cosine,
                maximumShiftMm=float(np.linalg.norm(vertices-positions, axis=1).max())), vertices*.001, normals


def fit(model, parts):
    skin = model.triangles(['FJ2810'])
    deep = model.triangles([k for k, p in parts.items() if p['system'] in ('muscle', 'bone')])
    names = {p['nameEn']: k for k, p in parts.items()}
    for region, (sheets, _, _) in REGIONS.items():
        for side, sign in [('left', 1), ('right', -1)]:
            ids = [names[side+' '+s] for s in sheets]
            assert all(k.startswith('ZA_') and parts[k]['tissueType'] == 'fascia' for k in ids)
            surface = model.triangles(ids)
            lo, hi = surface.min(axis=(0, 1))-30, surface.max(axis=(0, 1))+30
            def nearby(tris):
                return tris[((tris.max(axis=1)>lo) & (tris.min(axis=1)<hi)).all(axis=1)]
            mapping = deformation(skin, nearby(deep), surface, region, sign)
            for k in ids:
                yield k, transform(model, k, mapping)
            print('Fitted', side, region, flush=True)


def raster(triangles, size):
    """Largest signed depth on a 1 mm grid. Only visit each triangle's bounding box."""
    h, w = size
    lo = np.maximum(np.ceil(triangles[:, :, :2].min(1)).astype(int), (0, 0))
    hi = np.minimum(np.floor(triangles[:, :, :2].max(1)).astype(int), (w-1, h-1))
    span = hi-lo+1
    count = np.maximum(span[:, 0], 0) * np.maximum(span[:, 1], 0)
    i = np.repeat(np.arange(len(count)), count)
    n = np.arange(len(i))-(np.cumsum(count)-count)[i]
    x = lo[i, 0]+n%span[i, 0]
    y = lo[i, 1]+n//span[i, 0]
    a, b, c = triangles.transpose(1, 0, 2)
    b, c = b-a, c-a
    det = (b[:, 0]*c[:, 1]-b[:, 1]*c[:, 0])[i]
    dx, dy = x-a[i, 0], y-a[i, 1]
    with np.errstate(invalid='ignore', divide='ignore'):
        u = (dx*c[i, 1]-dy*c[i, 0])/det
        v = (dy*b[i, 0]-dx*b[i, 1])/det
        valid = (u>=-1e-7) & (v>=-1e-7) & (u+v<=1.0000001) & (abs(det)>1e-9)
    k = i[valid]
    z = a[k, 2]+b[k, 2]*u[valid]+c[k, 2]*v[valid]
    grid = np.full(size, -5000.)
    np.maximum.at(grid, (y[valid], x[valid]), z)
    return grid


def blur(field, iterations):
    for _ in range(iterations):
        padded = np.pad(field, 1, mode='edge')
        along = padded[:-2]+2*padded[1:-1]+padded[2:]
        field = (along[:, :-2]+2*along[:, 1:-1]+along[:, 2:])/16.
    return field


def sample(grid, xy):
    """Bilinear sampling in the local 1 mm grid."""
    i, j = np.floor(xy[:, :2]).astype(int).T
    i = i.clip(0, grid.shape[1]-2)
    j = j.clip(0, grid.shape[0]-2)
    a, b = (xy[:, 0]-i).clip(0, 1), (xy[:, 1]-j).clip(0, 1)
    return ((1-a)*grid[j, i]+a*grid[j, i+1])*(1-b)+((1-a)*grid[j+1, i]+a*grid[j+1, i+1])*b


def maximum_filter(field):
    h, w = field.shape
    pad = np.pad(field, 2, mode='edge')
    return np.maximum.reduce([pad[i:i+h, j:j+w] for i in range(5) for j in range(5)])


def smooth_depth(depth, iterations, minimum=1.e-6):
    # Never blend the empty depth sentinel into a measured depth.
    mask = depth > -4000
    weight = blur(mask.astype(float), iterations)
    return blur(np.where(mask, depth, 0), iterations)/np.maximum(weight, minimum)


def local_fit(outer_mesh, inner_mesh, subject, bounds, direction, maximum, inward=0, fade=21):
    """Map a sheet outwards or a superficial muscle inwards in a tangent plane.

    The depth fade isolates the front of the patch. E.g. a correction to the
    dorsum should not translate the sole in the same projected column.
    For muscles, inward specifies the side to sample near the midline.
    """
    d = np.array(direction, dtype=float)
    d /= np.linalg.norm(d)
    u = np.cross([0, 1, 0], d)
    u /= np.linalg.norm(u)
    basis = np.stack([u, np.cross(d, u), d], axis=1)
    lower, upper = bounds

    def crop(t):
        mask = ((t.max(axis=1) > lower-12) & (t.min(axis=1) < upper+12)).all(axis=1)
        if inward:
            mask &= t[:, :, 0].mean(axis=1)*inward > 0
        return t[mask] @ basis

    patch = crop(subject)
    shift = np.floor(patch.min(axis=(0, 1)))-12
    size = np.ceil((patch-shift).max(axis=(0, 1)))[[1, 0]].astype(int)+12
    wall = raster(crop(outer_mesh)-shift, size)
    deep = raster(crop(inner_mesh)-shift, size)
    z = raster(patch-shift, size)
    room = wall-z
    valid = (wall > -4000) & (z > -4000)
    if inward:
        valid &= abs(room) < 14
        desired = np.clip(1.35-room, 0, maximum)
        move = blur(maximum_filter(maximum_filter(desired*valid)), 56)
        bone = smooth_depth(maximum_filter(deep), 16, .01)
        outer = smooth_depth(z, 8)
    else:
        valid &= (deep > -4000) & (room < 21) & (deep-z < 18)
        available = np.maximum(room-.48, 0.)
        desired = np.clip(deep+1.35-z, 0, np.minimum(maximum, available))
        weight = blur(valid.astype(float), 14)
        move = blur(desired*valid, 14)/np.maximum(weight, .25)
        peak = blur(maximum_filter(desired*valid), 6)
        near = -maximum_filter(-np.where(valid, available, 99))
        limit = smooth_depth(np.where(valid, available, -5000), 5, .01)
        move = np.minimum(np.maximum(move, peak), np.minimum(near, limit))
        outer = smooth_depth(z, 3)

    def mapping(points):
        local = points @ basis-shift
        margin = np.minimum(points-lower, upper-points).min(axis=1)
        depth = local[:, 2]-sample(outer, local)
        if inward:
            front = np.clip(1+(depth+1)/25, 0, 1)
            clearance = np.clip((local[:, 2]-sample(bone, local)-1)/fade, 0, 1)
            weight = -np.clip(margin/22, 0, 1)*np.minimum(front, clearance)
        else:
            weight = np.clip(margin/12, 0, 1)*np.clip(1+(depth+2)/8, 0, 1)
            # Taper before the toes and the thin lateral borders of the hand.
            x, y, z = points.T
            if d[1] > .8:
                weight *= 1-np.clip((abs(x)-101)/11, 0, 1)*np.clip((z-189)/11, 0, 1)
            if d[2] < -.7 and d[1] < -.37:
                band = np.clip((315-abs(x))/7, 0, 1)*np.clip((abs(x)-235)/7, 0, 1)
                weight *= 1-np.clip((y-750)/12, 0, 1)*(1-band)
        return points+(weight*sample(move, local))[:, None]*d

    return mapping



# Values are asset-local bounds in mm and outward directions, not anatomical measurements.
PATCHES = [
    ('dorsal fascia of hand', (200, 717, 85), (344, 901, 219), (0, -.49, -1), 6),
    ('extensor retinaculum of wrist', (208, 850, 65), (310, 920, 160), (0, -.30, -1), 7),
    ('superior extensor retinaculum of ankle', (26, 94, 39), (141, 162, 141), (0, .1, 1), 10),
    ('inferior extensor retinaculum of ankle', (26, 65, 42), (141, 124, 151), (0, .32, 1), 10),
    ('crural fascia', (16, -12, 89), (178, 88, 252), (0, 1, .49), 9),
    ('crural fascia', (14, 61, 68), (151, 178, 155), (0, .25, 1), 6),
    ('crural fascia', (8, 135, 0), (145, 449, 145), (-.95, 0, -.30), 5),
    ('crural fascia', (8, 320, 53), (135, 474, 155), (-.8, 0, 1), 5),
    ('fascia lata', (0, 426, 51), (153, 789, 175), (-.8, 0, 1), 5),
    ('fascia lata', (40, 416, 50), (177, 773, 170), (.30, 0, 1), 4),
    ('investing abdominal fascia', (-15, 935, 120), (150, 1220, 235), (.21, 0, 1), 3),
    ('pectoral fascia', (-16, 1200, 136), (140, 1410, 255), (0, 0, 1), 4),
    ('deltoid fascia', (125, 1290, 60), (239, 1454, 160), (0, .37, 1), 4),
]
# Last two fields specify displacement limit and the fade near bone in mm.
MUSCLES = [
    ('{side} sartorius', ('crural fascia', 'fascia lata'), (1, 341, 37), (113, 728, 160), (-.78, 0, .66), 8, 12),
    ('{side} vastus lateralis', ('crural fascia', 'fascia lata'), (66, 413, 46), (183, 775, 161), (.86, 0, .58), 5.5, 21),
    ('{side} external oblique', ('investing abdominal fascia', 'pectoral fascia'), (-10, 949, 116), (163, 1284, 247),
     (.38, 0, 1), 2, 21),
    ('{side} fibularis longus', ('crural fascia',), (66, 115, 0), (155, 414, 124), (1, 0, -.38), 3.5, 21),
    ('medial head of {side} gastrocnemius', ('crural fascia',), (-4, 165, -22), (95, 433, 90), (-1, 0, -.45), 9, 17)
]

def protect_guide(mapping, locked):
    """Taper the medial calf correction to zero at every bound triangle vertex."""
    def restricted(points):
        distance = np.linalg.norm(points[:, None]-locked, axis=2).min(1)
        scale = np.clip((distance-.15)/14, 0, 1)*np.clip((58-abs(points[:, 0]))/17, 0, 1)
        return points+(mapping(points)-points)*scale[:, None]
    return restricted


def contact_fit(models, parts, links):
    standard = models['standard']
    original = {}
    stats = {q: {} for q in models}

    def place(q, key, vertices, normals, minimum):
        model = models[q]
        original.setdefault((q, key), model.field(key, 'POSITION')[1].astype('d')*1000)
        stats[q][key] = min(stats[q].get(key, 1.), minimum)
        for name, values in [('POSITION', vertices), ('NORMAL', normals)]:
            acc, data = model.field(key, name)
            data[:] = values
            for field, fn in [('min', np.min), ('max', np.max)]:
                if field in acc:
                    acc[field] = fn(data, axis=0).tolist()

    def share(key, result):
        metrics, vertices, normals = result
        assert key.startswith('ZA_')
        for name in ('POSITION', 'NORMAL', 'indices'):
            assert np.array_equal(standard.field(key, name)[1], models['low'].field(key, name)[1])
        for quality in models:
            place(quality, key, vertices, normals, metrics['minJacobian'])

    # Joint cross-sections for adjacent sheets, then local contact near bends.
    for key, result in fit(standard, parts):
        share(key, result)
    assert len(stats['standard']) == 16
    skin = standard.triangles(['FJ2810'])
    deep = standard.triangles([k for k, p in parts.items() if p['system'] in ('muscle', 'bone')])
    bones = standard.triangles([k for k, p in parts.items() if p['system'] == 'bone'])
    names = {p['nameEn']: k for k, p in parts.items()}
    guides = {key: sorted({index for link in links for path in link['paths']
                           for ref in path['sourceGeometrySamples'] if ref['nodeName'] == key
                           for index in ref['vertexIndices']}) for key in ('FJ1397', 'FJ1397M')}
    assert set(map(len, guides.values())) == {16, 19}
    for side, sign in [('left', 1), ('right', -1)]:
        mirror = np.array([sign, 1, 1])
        for field, lower, upper, direction, maximum in PATCHES:
            key = names[side+' '+field]
            bounds = np.sort(np.array([lower, upper])*mirror, axis=0)
            mapping = local_fit(skin, deep, standard.triangles([key]), bounds, direction*mirror, maximum)
            share(key, transform(standard, key, mapping, local=True))
        for field, sheets, lower, upper, direction, maximum, fade in MUSCLES:
            key = names[field.format(side=side)]
            assert key.startswith('FJ') and parts[key]['system'] == 'muscle'
            bounds = np.sort(np.array([lower, upper])*mirror, axis=0)
            surface = standard.triangles([names[side+' '+s] for s in sheets])
            body = np.concatenate([m.triangles([key]) for m in models.values()])
            mapping = local_fit(surface, bones, body, bounds, direction*mirror, maximum, inward=sign, fade=fade)
            if key in guides:
                locked = standard.field(key, 'POSITION')[1][guides[key]].astype('d')*1000
                mapping = protect_guide(mapping, locked)
            for q, model in models.items():
                metrics, vertices, normals = transform(model, key, mapping, local=True)
                if q == 'standard' and key in guides:
                    for name, values in [('POSITION', vertices), ('NORMAL', normals)]:
                        before = model.field(key, name)[1][guides[key]]
                        assert np.array_equal(before, values[guides[key]].astype('<f4'))
                place(q, key, vertices, normals, metrics['minJacobian'])

    # Check the cumulative change on the encoded float32 positions. This also
    # catches flips from a sequence of individually valid maps.
    for key in stats['standard']:
        positions = []
        for q, model in models.items():
            before = original[q, key]
            vertices = model.field(key, 'POSITION')[1]
            positions.append(vertices)
            after = vertices.astype('d')*1000
            faces = model.field(key, 'indices')[1]
            def vectors(p):
                a, b, c = p[faces].transpose(1, 0, 2)
                v = np.cross(b-a, c-a)
                return v/np.linalg.norm(v, axis=1)[:, None]
            cosine = (vectors(before)*vectors(after)).sum(axis=1).min()
            if not cosine >= .25:
                raise ValueError(('Excessive cumulative face rotation', q, key, cosine))
            stats[q][key] = dict(minJacobian=stats[q][key], minFaceCosine=float(cosine),
                                 maximumShiftMm=float(np.linalg.norm(after-before, axis=1).max()),
                                 min=vertices.min(0).tolist(), max=vertices.max(0).tolist())
        combined = np.concatenate(positions)
        parts[key].update(bounds=dict(min=combined.min(0).tolist(), max=combined.max(0).tolist()),
                          registrationMethod=('regional-map-v1-and-surface-fit-v1' if key.startswith('ZA_')
                                              else 'local-surface-contact-v1'))
    return stats


def stage(source, dest):
    if digest(source.read_bytes()) != BASELINE:
        raise ValueError('Expected the original 0.5.11 APK')
    (dest/'models').mkdir(parents=True, exist_ok=True)
    result = dict(sourceApkSha256=BASELINE, algorithmSha256=digest(Path(__file__).read_bytes()),
                  geometryReview='teaching-only', qualities={})
    with zipfile.ZipFile(source) as apk:
        raw = apk.read('assets/anatomy.json')
        result['previousAnatomySha256'] = digest(raw)
        anatomy = json.loads(raw)
        parts = {p['id']: p for p in anatomy['structures']}
        models = {}
        for record in anatomy['models']:
            q = record['quality']
            raw = apk.read('assets/models/body-'+q+'.glb')
            assert digest(raw) == record['sha256']
            models[q] = Model(raw)
        links = json.loads(apk.read('assets/content/fascia.json'))['connections']
        changes = contact_fit(models, parts, links)
        linked = {k for c in links for k in c['structureIds']}
        assert linked.intersection(changes['standard']) == {'FJ1397', 'FJ1397M'}
        assert len(changes['standard']) == 32
        for record in anatomy['models']:
            q = record['quality']
            blob = models[q].export()
            result['qualities'][q] = dict(before=record['sha256'], after=digest(blob), nodes=changes[q])
            record.update(sha256=digest(blob), bytes=len(blob))
            (dest/f'models/body-{q}.glb').write_bytes(blob)
    payload = (json.dumps(anatomy, ensure_ascii=False, indent=2)+'\n').encode()
    (dest/'anatomy.json').write_bytes(payload)
    result['anatomySha256'] = digest(payload)
    (dest/'surface-fit-report.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


def apply(result, dest):
    """Only replace an untouched input or a previous deterministic output from this step."""
    from inspect_skin_fix import geometry
    assets = ROOT/'app/src/main/assets'
    manifests = ROOT/'manifests'
    outputs = ['anatomy.json']
    last = manifests/'model-surface-fit.json'
    prior = json.loads(last.read_text()) if last.exists() else result
    assert prior['sourceApkSha256'] == BASELINE
    assert digest((assets/'anatomy.json').read_bytes()) in (
        result['previousAnatomySha256'], result['anatomySha256'], prior['anatomySha256'])
    for quality, entry in result['qualities'].items():
        name = 'models/body-'+quality+'.glb'
        assert digest((assets/name).read_bytes()) in (
            entry['before'], entry['after'], prior['qualities'][quality]['after'])
        nodes = geometry(dest/name)[0]['nodes']
        for key, node in entry['nodes'].items():
            node['payloads'] = nodes[key]
        outputs.append(name)
    def save(name, data):
        (manifests/name).write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')
    manifests.mkdir(exist_ok=True)
    if (manifests/'model-build.json').is_file():
        build = json.loads((manifests/'model-build.json').read_text())
        skin = json.loads((manifests/'model-skin-occlusion.json').read_text())
        for record in build['outputs']:
            q = record['quality']
            record.update(sha256=result['qualities'][q]['after'], bytes=(dest/f'models/body-{q}.glb').stat().st_size)
        build['anatomyMetadata']['sha256'] = result['anatomySha256']
        build['surfaceFitManifest'] = 'manifests/model-surface-fit.json'
        skin['input']['sha256'] = result['qualities']['low']['after']
        script = 'tools/assets/fit_fascia_surfaces.py'
        if not any(p['path'] == script for p in build['pipelineFiles']):
            build['pipelineFiles'].append(dict(path=script))
        for item in build['pipelineFiles']+build['licenseFiles']:
            if item['path'] in (script, 'tools/assets/verify_models.py',
                                'tools/assets/README.md', 'licenses/MODEL-NOTICE.md'):
                item['sha256'] = digest((ROOT/item['path']).read_bytes())
        save('model-build.json', build)
        save('model-skin-occlusion.json', skin)
    save('model-surface-fit.json', result)
    for name in outputs:
        (assets/name).write_bytes((dest/name).read_bytes())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--apply', action='store_true', help='Install into the project after checking the input hashes')
    args = parser.parse_args()
    if args.destination.resolve() == (ROOT/'app/src/main/assets').resolve():
        parser.error('Use a separate staging directory')
    report = stage(args.baseline, args.destination)
    if args.apply:
        apply(report, args.destination)
