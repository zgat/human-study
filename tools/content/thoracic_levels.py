"""Subject-specific chest sections. Origin and all displacements are in metres."""
from functools import lru_cache

import numpy as np

from side_chest_anchors import section_points

# Interspace, transverse column (teaching cun). Do not change the chest
# transverse denominator using an axial sternum measurement.
COLUMNS = {
    'st15': (2,4), 'st16': (3,4), 'st18': (5,4), 'lr14': (6,4),
    'sp17': (5,6), 'sp18': (4,6), 'sp19': (3,6), 'sp20': (2,6),
    'ki22': (5,2), 'ki23': (4,2), 'ki24': (3,2), 'ki25': (2,2),
    'ki26': (1,2), 'pc1': (4,5)
}
MIDLINE = {'cv17':4, 'cv18':3, 'cv19':2, 'cv20':1}
POINT_IDS = set(COLUMNS) | set(MIDLINE) | {'ki27','lu1','lu2','gb24'}


def landmark(pid, side, find, mesh, project, upper):
    sign = -1 if side == 'right' else 1
    references = ['FJ2810']
    def source(name):
        fid = find(name)
        if fid not in references:
            references.append(fid)
        return mesh(fid)

    def margins(number, start, origin, direction):
        # Intersect ribs and costal cartilage with the same vertical plane.
        # Suppress the posterior crossing when measuring an anterior level.
        bounds = []
        orth = np.cross(direction, [0,1,0])
        for i in [number, number + 1]:
            word = 'first second third fourth fifth sixth seventh'.split()[i-1]
            ys = []
            for kind in ['rib','costal cartilage']:
                v, f = source(f'{start} {word} {kind}')
                u = (v-origin) @ orth
                if u.min() > 0 or u.max() < 0:
                    continue
                coords = np.column_stack((u, v[:,1], (v-origin)@direction))
                hits = section_points(coords, f, 0, 0.)
                ys.extend(hits[hits[:,2] > .001,1])
            if not ys:
                return None
            bounds.append((min(ys), max(ys)))
        lo, hi = bounds[1][1], bounds[0][0]
        return (lo,hi) if hi > lo else None

    def anterior(x,y):
        return project(x,y,require_intersection=True)

    if pid == 'ki27':
        x = sign*.052
        cut = section_points(*source(side+' clavicle'),0,x)
        y = min(cut[:,1]) - .001
        method = 'inferior-clavicular-edge'
    elif pid == 'lu1':
        # The standard specifies horizontal alignment. Rib 1 does not
        # physically extend to the 6-cun column in this model.
        x = sign*.156
        y = upper(side)[0]['st14'][1]
        references.append('st14')
        method = 'horizontal-first-interspace-level'
    elif pid == 'lu2':
        v,_ = source(side+' scapula')
        coracoid = v[v[:,2] > v[:,2].max()-.006]
        x,y = sign*.156, float(np.median(coracoid[:,1]))
        method = 'coracoid-anterior-prominence'
    elif pid == 'gb24':
        # The eighth costal cartilage is missing. Use the adjacent ends of
        # the anterior arcs as a height proxy; never use a dorsal rib here.
        a,_ = source(side+' seventh rib')
        b,_ = source(side+' eighth rib')
        x = sign*.104
        y = (a[a[:,2]>a[:,2].max()-.01,1].min()+b[b[:,2]>b[:,2].max()-.006,1].max())/2
        method = 'anterior-seventh-eighth-rib-end-proxy'
    elif pid in MIDLINE:
        # The sternum has no intercostal space. Transfer the bilateral
        # parasternal levels to the centre after measuring both sides.
        intervals = [margins(MIDLINE[pid],s,[lat*.028,0,.096],np.array([0.,0.,1.]))
                     for s,lat in [('left',1),('right',-1)]]
        if not all(intervals):
            raise ValueError((pid,intervals))
        x,y = 0.,float(np.mean(intervals))
        method = 'bilateral-parasternal-level'
    else:
        n,column = COLUMNS[pid]
        x = sign*column*.026
        y = (1.373,1.353,1.320,1.290,1.253,1.210)[n-1]
        frontal = margins(n,side,[x,0,.096],np.array([0.,0.,1.]))
        # The skin radius depends on height. Re-evaluate the plane until
        # the resulting point is in its own interspace.
        for _ in range(12):
            p = anterior(x,y)
            centre = (anterior(0.,y)+project(0.,y,'back',require_intersection=True))/2
            direction = p-centre
            direction /= np.linalg.norm(direction)
            radial = margins(n,side,centre,direction)
            if radial is None:
                raise ValueError((pid,side,'no radial section'))
            lo,hi = radial
            if frontal and min(hi,frontal[1])-max(lo,frontal[0])>.002:
                lo,hi = max(lo,frontal[0]),min(hi,frontal[1])
            target = (lo+hi)*.5
            if abs(target-y)<.00005:
                break
            y += (target-y)*.75
        if not lo < y < hi:
            raise ValueError((pid,side,'outside local rib gap'))
        method = 'radial-interspace-'+str(n)
    return anterior(x,y),references,method+'-provisional'
