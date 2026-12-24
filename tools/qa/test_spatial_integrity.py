"""Independent regression against packaged triangle meshes, in millimetres."""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'app/src/main/assets'
sys.path.insert(0, str(ROOT / 'tools/content'))
from build_fascia import Model


def read(name):
    return json.loads((ASSETS / name).read_text())


def crossings(triangles, origin, direction):
    # Moller-Trumbore, with a two-sided test and duplicate edge hits merged.
    a, b, c = triangles.transpose(1, 0, 2)
    e, f = b-a, c-a
    h = np.cross(direction, f)
    dot = lambda a, b: np.einsum('ij,ij->i', a, b)
    det = dot(e, h)
    s = origin-a
    k = np.cross(s, e)
    with np.errstate(all='ignore'):
        u, v, distance = dot(s, h)/det, (k @ direction)/det, dot(k, f)/det
    ok = (abs(det) > 1e-8) & (u >= -1e-9) & (v >= -1e-9) & (u+v <= 1+1e-9)
    return np.unique(distance[ok].round(7))


def winding(triangles, position):
    # Solid angle works even if the segment starts or ends inside a bone.
    a, b, c = (triangles-position).transpose(1, 0, 2)
    dot = lambda a, b: np.einsum('ij,ij->i', a, b)
    x, y, z = (np.linalg.norm(v, axis=1) for v in (a, b, c))
    angles = np.arctan2(dot(a, np.cross(b, c)), x*y*z + x*dot(b,c) + y*dot(a,c) + z*dot(a,b))
    return angles.sum() / (2*np.pi)


class SpatialIntegrityTest(unittest.TestCase):
    def test_point_bindings_and_sacral_coverage(self):
        points = {p['id']: p for p in read('content/acupoints.json')['points']}
        instances = [i for p in points.values() for i in p['instances']]
        self.assertEqual(843, len(instances))
        self.assertEqual(len(instances), len({tuple(i['anchor']['position']) for i in instances}))
        bladder = next(m for m in read('content/meridians.json')['meridians'] if m['id']=='BL')
        for side, sign in [('left', 1), ('right', -1)]:
            def anchor(pid):
                return next(i['anchor'] for i in points[pid]['instances'] if i['side']==side)
            def pos(pid):
                return np.array(anchor(pid)['position'])*1000
            self.assertEqual('FJ2811', anchor('ex-hn6')['sourceSurface'])
            self.assertGreater(sign*pos('extra-qianzheng')[0], 50)
            self.assertLess(pos('ex-hn14')[2], pos('te17')[2])
            self.assertGreater(pos('ki27')[1], pos('ki26')[1])
            self.assertGreater(np.linalg.norm(pos('si4')-pos('si5')), 5)
            ids = ['bl31', 'bl32', 'bl33', 'bl34']
            branch = next(p for p in bladder['paths'] if p['side']==side and 'bl31' in p.get('pointIds', []))
            self.assertEqual(ids, branch['pointIds'][1:5])
            for key, sample in zip(ids, branch['points'][1:5]):
                self.assertEqual(anchor(key)['position'], sample)

    def test_no_relation_bridge_passes_through_bone_in_either_lod(self):
        paths = [p for c in read('content/fascia.json')['connections'] for p in c['paths']
                 if p['kind']=='unoriented_connection_schematic']
        self.assertEqual(16, len(paths))
        bones = [s for s in read('anatomy.json')['structures'] if s['system']=='bone']
        for quality in ('standard', 'low'):
            model = Model(ASSETS / f'models/body-{quality}.glb')
            boxes, cache = {}, {}
            for bone in bones:
                key = bone['id']
                primitive = model.doc['meshes'][model.nodes[key]['mesh']]['primitives'][0]
                acc = model.doc['accessors'][primitive['attributes']['POSITION']]
                boxes[key] = np.array([acc['min'], acc['max']])*1000
            for path in paths:
                points = np.asarray(path['points'])*1000
                for a, b in zip(points, points[1:]):
                    size = np.linalg.norm(b-a)
                    self.assertGreater(size, 0)
                    direction = (b-a)/size
                    lo, hi = np.minimum(a,b), np.maximum(a,b)
                    for key, (lower, upper) in boxes.items():
                        if np.any(lo > upper) or np.any(hi < lower):
                            continue
                        if key not in cache:
                            mesh = model.mesh(key)
                            cache[key] = np.asarray(mesh['vertices'])[mesh['faces']]*1000
                        triangles = cache[key]
                        hits = crossings(triangles, a, direction)
                        stops = [0., *hits[(hits>0) & (hits<size)], size]
                        for start, end in zip(stops, stops[1:]):
                            if end-start < .05:  # Ignore numerical surface contacts below 50 micrometres.
                                continue
                            inside = abs(winding(triangles, a+direction*((start+end)*.5)))
                            self.assertLessEqual(inside, .5, (quality, path['id'], key, end-start))


if __name__ == '__main__':
    unittest.main()
