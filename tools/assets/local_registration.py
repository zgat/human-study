"""Regional registration for the Z-Anatomy supplements of the 0.5.9 male atlas.

Input is the pinned 0.5.9 APK so transformations cannot accumulate. Keep the
BodyParts3D geometry, topology and material assignments byte-identical. The
same continuous map applies to both LODs, with normals transformed by J^-T.
"""
import argparse
import hashlib
import json
import struct
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BASELINE = 'bc490a7b837c500d342bb099f52f1797be7ea638184cd12bae5ac72edb36d708'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def transform(coords, region):
    """Millimetre control offsets for this asset pair only, in common Y-up space.

    Controls use corresponding muscle extents (orbit, wrist, shoulder, leg),
    constrained by the outer skin sections. Tissue boundaries are shared
    across muscle and connective layers. This is a teaching registration.
    """
    x, y, z = coords.T
    def curve(*knots):
        return np.interp(y, *zip(*knots))
    def clamp(v):
        return np.clip(v, 0., 1.)
    if region == 'head_neck':
        # Extraocular muscle pairs have a 12 mm depth and 4 mm superior
        # offset. Fade towards the occiput and the cervical base.
        head = clamp((y-1440)/110)
        front = clamp((z-55)/75)
        u = x*(1-.035*head-.050*head*clamp((141-z)/42))
        v = y-4*head
        cervix = curve((1360,0),(1410,12),(1435,19),(1500,9),(1560,0))
        w = z-head*(13.5*front-1.5*(1-front))-cervix*clamp((z-70)/60)
    elif region == 'upper_limb':
        # Pronator quadratus and hand intrinsics, with arm/shoulder controls.
        side = np.clip(x/120,-1,1)
        u = x-side*curve((720,10),(840,9),(940,8.5),(1250,6),(1390,3))
        v = y+curve((720,23),(840,19),(940,16),(1250,6),(1400,1))
        w = z+curve((730,0),(900,1),(1250,3),(1380,0))
        # Preserve the separation of palmar and dorsal sheets while fitting
        # the soft-tissue envelope along the tilted forearm and hand axes.
        u -= .067*(u-side*curve((730,279),(850,252),(940,248),(1090,214),(1260,185),(1380,166)))
        w -= .056*(w-curve((730,193),(845,135),(930,111),(1100,65),(1260,73),(1380,81)))
        v -= 2.5*clamp((y-1385)/40)
        u -= .055*(u-side*280)*clamp((865-v)/48)*clamp((v-756)/44)
        w += 2.5*clamp((v-770)/30)*clamp((855-v)/35)*clamp((abs(u)-278)/20)
    elif region == 'lower_limb':
        # Feet are abducted relative to the supplement. Correct rotation
        # around each ankle instead of globally shifting both legs.
        foot = clamp((y-150)/-110)
        side = np.clip(x/30,-1,1)
        angle = foot*.19
        dx,dz = x-side*82,z-78
        u = side*82 + dx*np.cos(angle) + side*dz*np.sin(angle)
        u += side*curve((50,-2),(200,-4),(355,-6),(470,0),(810,1),(970,-2))
        v = y+curve((45,-11),(230,-5),(360,-7),(460,0),(700,9),(950,16))
        w = 78 + dz*np.cos(angle) - side*dx*np.sin(angle)
        w += curve((40,8),(210,10),(365,10),(460,0),(710,-7),(940,-9))
        calf = curve((50,0),(150,1),(320,1),(430,0))
        u -= (.075*calf+.038*clamp((y-440)/100))*(u-side*80)
        w -= .065*calf*(w-70)
        # Constrain the medial gluteal fold and distal tip of the foot.
        w += 11*clamp((y-725)/70)*clamp((55-abs(x))/32)*clamp((65-z)/35)
        w -= 5*foot*clamp((z-170)/50)
        # Dorsomedial midfoot and medial thigh are the tightest clearances.
        v -= 4*foot*clamp((v-22)/20)*clamp((w-115)/35)*clamp((106-abs(u))/25)
        u += 6*side*clamp((48-abs(u))/25)*curve((450,0),(550,1),(660,1),(750,0))
        u += 3*side*foot*clamp((w-115)/40)*clamp((112-abs(u))/25)
        u -= 2*side*clamp((abs(u)-115)/25)*curve((450,0),(540,1),(630,1),(750,0))
        v += 2.5*foot*clamp((z-170)/50)
    elif region == 'trunk':
        front = clamp((z-70)/70)
        u = x*curve((800,.99),(1180,.967),(1400,.984))
        v = y+curve((875,11),(1060,4),(1270,-3),(1420,-2))
        w = z+(1-front)*curve((900,-5),(1030,-4),(1170,4),(1340,4))
        w -= front*curve((900,6),(1130,10),(1340,7),(1430,13))
        u -= np.sign(x)*1.5*clamp((abs(u)-105)/25)*curve((1040,0),(1150,1),(1210,1),(1290,0))
    else:
        raise ValueError(region)
    return np.column_stack([u,v,w])


def register(raw, parts):
    length = struct.unpack_from('<I',raw,12)[0]
    doc = json.loads(raw[20:20+length])
    binary = bytearray(raw[28+length:])
    def field(index):
        acc = doc['accessors'][index]
        bv = doc['bufferViews'][acc['bufferView']]
        assert acc['componentType']==5126 and acc['type']=='VEC3' and not bv.get('byteStride')
        offset = bv.get('byteOffset',0)+acc.get('byteOffset',0)
        return acc,np.frombuffer(binary,offset=offset,count=acc['count']*3,dtype='<f4').reshape(-1,3)
    changes = {}
    for node in doc['nodes']:
        key = node['name']
        if not key.startswith('ZA_'):
            continue
        region = parts[key]['region']
        attributes = doc['meshes'][node['mesh']]['primitives'][0]['attributes']
        acc,xyz = field(attributes['POSITION'])
        normal_acc,normals = field(attributes['NORMAL'])
        p = xyz.astype('d')*1000
        q = transform(p,region)
        delta = .002
        jac = np.stack([(transform(p+d,region)-transform(p-d,region))/(2*delta)
                        for d in np.eye(3)*delta],axis=2)
        determinants = np.linalg.det(jac)
        if not np.all(determinants>.4):
            raise ValueError(('invalid deformation',key,determinants.min()))
        n = np.linalg.solve(jac.transpose(0,2,1),normals.astype('d')[:,:,None])[:,:,0]
        normals[:] = n/np.linalg.norm(n,axis=1)[:,None]
        xyz[:] = q*.001
        for k,fn in [('min',np.min),('max',np.max)]:
            acc[k] = fn(xyz,axis=0).tolist()
            if k in normal_acc:
                normal_acc[k] = fn(normals,axis=0).tolist()
        changes[key] = dict(region=region,min=acc['min'],max=acc['max'],
                            minJacobian=float(min(determinants)),
                            maximumShiftMm=float(np.max(np.linalg.norm(q-p,axis=1))))
    assert len(changes)==134
    js = json.dumps(doc,ensure_ascii=False,separators=(',',':')).encode()
    js += b' '*(-len(js)%4)
    head = struct.pack('<4sIII4s',b'glTF',2,28+len(js)+len(binary),len(js),b'JSON')
    return head+js+struct.pack('<I4s',len(binary),b'BIN\0')+binary, changes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true',help='Install after checking both models and the original hashes')
    parser.add_argument('baseline',type=Path)
    parser.add_argument('destination',type=Path,help='Staging directory for anatomy.json and models/')
    args=parser.parse_args()
    if digest(args.baseline.read_bytes())!=BASELINE:
        raise ValueError('Expected the declared 0.5.9 arm64 APK')
    dest=args.destination
    (dest/'models').mkdir(parents=True,exist_ok=True)
    result=dict(sourceApkSha256=BASELINE,algorithmSha256=digest(Path(__file__).read_bytes()),
                geometryReview='teaching-only',qualities={})
    with zipfile.ZipFile(args.baseline) as apk:
        source=apk.read('assets/anatomy.json')
        result['previousAnatomySha256']=digest(source)
        anatomy=json.loads(source)
        parts={s['id']:s for s in anatomy['structures']}
        for record in anatomy['models']:
            q=record['quality']
            name='models/body-'+q+'.glb'
            raw=apk.read('assets/'+name)
            assert digest(raw)==record['sha256']
            blob,changes=register(raw,parts)
            result['qualities'][q]=dict(before=digest(raw),after=digest(blob),nodes=changes)
            for k in list(record):
                if k.startswith('existing'):
                    del record[k]
            record.update(sha256=digest(blob),bytes=len(blob))
            (dest/name).write_bytes(blob)
    for key,part in parts.items():
        if not key.startswith('ZA_'):
            continue
        stats=[r['nodes'][key] for r in result['qualities'].values()]
        part['bounds']={k:fn([s[k] for s in stats],axis=0).tolist() for k,fn in [('min',np.min),('max',np.max)]}
        part['registrationMethod']='base-translation-then-regional-map-v1'
    payload=(json.dumps(anatomy,ensure_ascii=False,indent=2)+'\n').encode()
    (dest/'anatomy.json').write_bytes(payload)
    result['anatomySha256']=digest(payload)
    (dest/'registration-report.json').write_text(json.dumps(result,indent=2)+'\n')
    if args.apply:
        apply(dest,result)
    print('Regionally registered',len(changes),'supplements in both meshes')


def apply(dest,result):
    from inspect_skin_fix import geometry
    root=ROOT/'app/src/main/assets'
    manifests=ROOT/'manifests'
    build=json.loads((manifests/'model-build.json').read_text())
    skin=json.loads((manifests/'model-skin-occlusion.json').read_text())
    def save(name,value):
        (manifests/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    assert digest((root/'anatomy.json').read_bytes()) in (result['previousAnatomySha256'],result['anatomySha256'])
    files=['anatomy.json']
    for record in build['outputs']:
        q=record['quality']
        entry=result['qualities'][q]
        name='models/body-'+q+'.glb'
        files.append(name)
        assert digest((root/name).read_bytes()) in (entry['before'],entry['after'])
        for key in list(record):
            if key.startswith('existing'):
                del record[key]
        record.update(sha256=entry['after'],bytes=(dest/name).stat().st_size)
        if q=='low':
            skin['input']['sha256']=entry['after']
        nodes=geometry(dest/name)[0]['nodes']
        for key,node in entry['nodes'].items():
            node['payloads']=nodes[key]
    build['anatomyMetadata']['sha256']=result['anatomySha256']
    build['registrationManifest']='manifests/model-registration.json'
    pipeline=build['pipelineFiles']
    if not any(x['path']=='tools/assets/local_registration.py' for x in pipeline):
        pipeline.append({'path':'tools/assets/local_registration.py'})
    for item in pipeline+build['licenseFiles']:
        if item['path']=='tools/assets/build_models.py':
            # Upstream palette change predates this step. The APK, not a fresh
            # run of the upstream generator, is the immutable geometry input.
            item.setdefault('originalBuildSha256',item['sha256'])
            item['sha256']=digest((ROOT/item['path']).read_bytes())
        if item['path'] in ('tools/assets/local_registration.py','tools/assets/verify_models.py','licenses/MODEL-NOTICE.md'):
            item['sha256']=digest((ROOT/item['path']).read_bytes())
    for name in files:
        (root/name).write_bytes((dest/name).read_bytes())
    save('model-build.json',build)
    save('model-skin-occlusion.json',skin)
    save('model-registration.json',result)


if __name__=='__main__':
    main()
