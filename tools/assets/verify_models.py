#!/usr/bin/env python3
"""Validate actual generated GLB bytes and shared anatomy metadata offline."""
import array
import hashlib
import json
import math
import struct
import sys
import zipfile
from pathlib import Path
from inspect_skin_fix import geometry

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'app/src/main/assets'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda: f.read(1024*1024), b''):
            h.update(data)
    return h.hexdigest()


def glb(path, anatomy):
    data = path.read_bytes()
    magic, version, length = struct.unpack_from('<4sII', data)
    assert (magic, version, length) == (b'glTF', 2, len(data))
    jslen, typ = struct.unpack_from('<I4s', data, 12)
    assert typ == b'JSON'
    doc = json.loads(data[20:20+jslen])
    assert doc['extras']['license'] == anatomy['source']['license']
    blen, typ = struct.unpack_from('<I4s', data, 20+jslen)
    assert typ == b'BIN\0'
    binary = memoryview(data)[28+jslen:]
    assert len(binary) == blen and blen - doc['buffers'][0]['byteLength'] in range(4)
    metadata = {s['id']: s for s in anatomy['structures']}
    node_ids = [n['name'] for n in doc['nodes']]
    assert len(node_ids) == len(set(node_ids))
    assert set(node_ids) == set(metadata)
    assert doc['scenes'][0]['nodes'] == list(range(len(node_ids)))
    assert next(m for m in doc['materials'] if m['name'] == 'skin')['alphaMode'] == 'BLEND'
    assert next(m for m in doc['materials'] if m['name'] == 'skin')['pbrMetallicRoughness']['baseColorFactor'][3] == 1
    assert all(m.get('alphaMode', 'OPAQUE') == 'OPAQUE' for m in doc['materials'] if m['name'] != 'skin')
    total_vertices = total_triangles = 0
    for node in doc['nodes']:
        assert not any(k in node for k in ['matrix','rotation','scale','translation'])
        mesh = doc['meshes'][node['mesh']]
        assert mesh['name'] == node['name'] == node['extras']['id']
        primitive = mesh['primitives'][0]
        assert primitive['mode'] == 4
        def values(index):
            a = doc['accessors'][index]
            view = doc['bufferViews'][a['bufferView']]
            width = {'VEC3':3, 'SCALAR':1}[a['type']]
            fmt = {5126:'f',5125:'I',5123:'H'}[a['componentType']]
            start = view.get('byteOffset',0) + a.get('byteOffset',0)
            nbytes = a['count'] * width * struct.calcsize(fmt)
            assert start + nbytes <= len(binary)
            assert nbytes == view['byteLength']
            out = array.array(fmt)
            out.frombytes(binary[start:start+nbytes])
            if sys.byteorder != 'little': out.byteswap()
            return a, out
        pa, pos = values(primitive['attributes']['POSITION'])
        na, norm = values(primitive['attributes']['NORMAL'])
        ia, indices = values(primitive['indices'])
        assert len(pos) == len(norm) == pa['count']*3
        assert na['count'] == pa['count'] and len(indices) % 3 == 0
        assert min(indices) >= 0 and max(indices) < pa['count']
        assert all(math.isfinite(v) for v in pos)
        assert all(math.isfinite(v) for v in norm)
        for i in range(0,len(norm),3):
            assert abs(sum(v*v for v in norm[i:i+3])-1) < 1e-4
        for axis in range(3):
            mn, mx = min(pos[axis::3]), max(pos[axis::3])
            assert abs(mn-pa['min'][axis]) < 1e-5 and abs(mx-pa['max'][axis]) < 1e-5
            assert mn >= metadata[node['name']]['bounds']['min'][axis]-1e-5
            assert mx <= metadata[node['name']]['bounds']['max'][axis]+1e-5
        total_vertices += pa['count']; total_triangles += len(indices)//3
    return {'path':str(path.relative_to(ROOT)), 'sha256':digest(path), 'bytes':len(data),
            'structures':len(node_ids), 'vertices':total_vertices, 'triangles':total_triangles,
            'nodeIds':node_ids}


def main():
    anatomy = json.loads((ASSETS/'anatomy.json').read_text())
    manifest = json.loads((ROOT/'manifests/model-build.json').read_text())
    for item in manifest['inputFiles']:
        assert digest(ROOT/item['file']) == item['sha256'], item['file']
    for item in manifest['pipelineFiles'] + manifest['licenseFiles']:
        assert digest(ROOT/item['path']) == item['sha256'], item['path']
    with zipfile.ZipFile(ROOT/'tools/assets/source/isa_BP3D_4.0_obj_99.zip') as z:
        assert z.testzip() is None
        # A separately range-fetched early skin must exactly match the finished ZIP.
        assert z.read('isa_BP3D_4.0_obj_99/FJ2810.obj') == (ROOT/'tools/assets/source/FJ2810.obj').read_bytes()
    structures = anatomy['structures']
    assert len({x['id'] for x in structures}) == len(structures)
    for x in structures:
        assert x['system'] in ['skin','muscle','organ','bone','connective','space','unknown']
        assert x.get('tissueType') and x.get('tissueTypeZh') and x.get('sourceConceptNoteZh')
        assert x['region'] in ['whole','head_neck','trunk','upper_limb','lower_limb']
        assert x['layer'] in ([1,2,3] if x['system']=='muscle' else [0])
        assert any('\u4e00' <= c <= '\u9fff' for c in x['nameZh'])
        assert x['translationStatus'] != 'pending'
        assert x['nodeName'] == x['id']
    for name in ['latissimus dorsi','rectus abdominis','internal abdominal oblique',
                 'transversus abdominis','masseter','temporalis','gluteus maximus',
                 'pectoralis major','biceps brachii','tibialis anterior']:
        assert any(name in x['nameEn'] for x in structures), name
    results = [glb(ASSETS/'models'/f'body-{q}.glb', anatomy) for q in ['standard','low']]
    assert results[0]['nodeIds'] == results[1]['nodeIds']
    assert results[1]['triangles'] < results[0]['triangles']
    _, standard_skin = geometry(ASSETS/'models/body-standard.glb')
    _, low_skin = geometry(ASSETS/'models/body-low.glb')
    for key in ['position','normal','indices']:
        assert standard_skin[key][1] == low_skin[key][1], key
        assert all(standard_skin[key][0][field] == low_skin[key][0][field]
                   for field in ['componentType','count','type'])
    assert digest(ASSETS/'anatomy.json') == manifest['anatomyMetadata']['sha256']
    muscle = [s for s in structures if s['system'] == 'muscle']
    assert all(s.get(k) for s in muscle for k in ['originZh','insertionZh','functionZh','descriptionSources','structureType'])
    assert all(s['learningReviewStatus'] == 'editorial-unreviewed' for s in muscle)
    occlusion_manifest = json.loads((ROOT/'manifests/model-skin-occlusion.json').read_text())
    occlusion_path = ROOT/occlusion_manifest['output']['path']
    occlusion = occlusion_path.read_bytes()
    magic, count = struct.unpack_from('<4sI',occlusion)
    assert magic == b'MSO1' and len(occlusion) == 8+count*36 and len(occlusion) <= 2000000
    assert digest(occlusion_path) == occlusion_manifest['output']['sha256']
    assert digest(ROOT/occlusion_manifest['input']['path']) == occlusion_manifest['input']['sha256']
    taxonomy=json.loads((ROOT/'manifests/model-taxonomy.json').read_text())
    assert taxonomy.get('initialAppendGeometryByteExact',taxonomy['existingGeometryByteExact']) and taxonomy['skinOcclusionUnchanged']
    exceptions=set(taxonomy.get('geometryExceptionIds',[]))
    assert digest(occlusion_path)==taxonomy['skinOcclusionSha256']
    # Check the new registration against the complete pre-registration inventory.
    # Historical invariants below are evaluated at the corresponding pipeline stage.
    expansion_path=ROOT/'manifests/model-fascia-expansion.json'
    original={q:geometry(ASSETS/f'models/body-{q}.glb')[0] for q in ('standard','low')}
    previous_anatomy=digest(ASSETS/'anatomy.json')
    previous_glb={q:digest(ASSETS/f'models/body-{q}.glb') for q in original}
    if manifest.get('surfaceFitManifest'):
        fit=json.loads((ROOT/manifest['surfaceFitManifest']).read_text())
        assert fit['algorithmSha256']==digest(ROOT/'tools/assets/fit_fascia_surfaces.py')
        assert fit['anatomySha256']==previous_anatomy
        previous_anatomy=fit['previousAnatomySha256']
        regional=json.loads((ROOT/manifest['registrationManifest']).read_text())
        linked={k for c in json.loads((ASSETS/'content/fascia.json').read_text())['connections'] for k in c['structureIds']}
        sheets={s['id'] for s in structures if s.get('registrationMethod')=='regional-map-v1-and-surface-fit-v1'}
        muscles={s['id'] for s in muscle if s.get('registrationMethod')=='local-surface-contact-v1'}
        assert muscles=={f'FJ{i}{side}' for side in ('','M') for i in (1434,1442,1452,1410,1397)}
        expected=sheets | muscles
        assert len(sheets)==22 and expected.intersection(linked)=={'FJ1397','FJ1397M'}
        before=json.loads(expansion_path.read_text())['modelsBefore']
        for q,actual in original.items():
            step=fit['qualities'][q]
            assert step['after']==previous_glb[q] and set(step['nodes'])==expected
            previous_glb[q]=step['before']
            for key,entry in step['nodes'].items():
                if key in sheets:
                    assert key.startswith('ZA_')
                    old=regional['qualities'][q]['nodes'][key]['payloads']
                    assert entry['payloads']==fit['qualities']['standard']['nodes'][key]['payloads']
                else:
                    old=before[q]['nodes'][key]
                assert entry['minJacobian']>.4 and entry['minFaceCosine']>=.25
                assert actual['nodes'][key]==entry['payloads']
                assert old['indices']==entry['payloads']['indices']
                assert all(old[a]['count']==entry['payloads'][a]['count'] for a in ('position','normal'))
                actual['nodes'][key]=old
    if manifest.get('registrationManifest'):
        registration=json.loads((ROOT/manifest['registrationManifest']).read_text())
        assert registration['algorithmSha256']==digest(ROOT/'tools/assets/local_registration.py')
        assert registration['anatomySha256']==previous_anatomy
        previous_anatomy=registration['previousAnatomySha256']
        expansion=json.loads(expansion_path.read_text())
        for q,actual in original.items():
            step=registration['qualities'][q]
            assert step['after']==previous_glb[q]
            old=expansion['modelsBefore'][q]['nodes'].copy()
            old.update({m['id']:m['targetPayloads'] for m in expansion['addedMeshes']})
            assert old.keys()==actual['nodes'].keys()
            assert set(step['nodes'])=={k for k in old if k.startswith('ZA_')}
            for key,entry in step['nodes'].items():
                assert entry['minJacobian']>.4
                assert actual['nodes'][key]==entry['payloads']
                assert old[key]['indices']==entry['payloads']['indices']
                for attr in ('normal','position'):
                    assert old[key][attr]['count']==entry['payloads'][attr]['count']
                actual['nodes'][key]=old[key]
            assert actual['nodes']==old
    for quality in ['standard','low']:
        actual=original[quality]
        previous=taxonomy['modelsBefore'][quality]['nodes']
        assert all(actual['nodes'][key]==value for key,value in previous.items() if key not in exceptions)
    if exceptions:
        fixed=json.loads((ROOT/'manifests/model-trapezius-fix.json').read_text())
        assert fixed['status']=='passed' and fixed['other1235GeometryPayloadsByteExact']
        assert exceptions==set(fixed['replacedIds'])
        for quality in ['standard','low']:
            actual=original[quality]
            assert all(actual['nodes'][key]==value for key,value in fixed['modelsBefore'][quality]['nodes'].items() if key not in exceptions)
    if expansion_path.exists():
        expansion=json.loads(expansion_path.read_text())
        assert expansion['status']=='passed' and expansion['baselineStructures']==1239
        assert expansion['addedStructures']==52 and len(structures)==expansion['totalStructures']==1291
        assert expansion['originalStructureMetadataValuesUnchanged']
        assert expansion['existingGeometryPayloadsByteExact']
        assert expansion['existingNodePrimitiveMaterialAccessorJsonUnchanged']
        assert expansion['newTierGeometryByteExact'] and expansion['skinOcclusionUnchanged']
        assert previous_anatomy==expansion['anatomyMetadata']['sha256']
        actual_by_quality=original
        for quality,actual in actual_by_quality.items():
            assert all(actual['nodes'][key]==value for key,value in expansion['modelsBefore'][quality]['nodes'].items())
        for item in expansion['addedMeshes']:
            assert actual_by_quality['standard']['nodes'][item['id']]==actual_by_quality['low']['nodes'][item['id']]==item['targetPayloads']
    else:
        assert len(structures)==1239
    assert next(x for x in structures if x['id']=='FJ3178')['nameZh']=='胸骨体'
    assert next(x for x in structures if x['id']=='FJ3153')['nameZh']=='剑突'
    assert all(next(x for x in structures if x['id']==key)['system']=='muscle'
               for key in ['FJ1520','FJ1520M','FJ1521','FJ1521M'])
    assert next(x for x in structures if x['id']=='FJ1448')['system']=='connective'
    for triangle in struct.iter_unpack('<9f',occlusion[8:]):
        assert all(math.isfinite(v) for v in triangle)
        a,b,c = triangle[:3],triangle[3:6],triangle[6:]
        u=[b[i]-a[i] for i in range(3)]; v=[c[i]-a[i] for i in range(3)]
        assert sum((u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3])**2 for i in range(3))>0
    for result in results:
        expected = next(x for x in manifest['outputs'] if x['path'] == result['path'])
        assert all(expected[k] == result[k] for k in ['sha256','bytes','structures','vertices','triangles'])
        del result['nodeIds']
    report = {'status':'passed','modelId':anatomy['modelId'], 'models':results,
              'anatomySha256':digest(ASSETS/'anatomy.json'),
              'checks':['source SHA-256','ZIP CRC','early skin equals complete archive',
                        'glTF headers and buffers','finite indexed geometry and unit normals',
                        'accessor bounds','same IDs and order across quality tiers',
                        'Chinese labels','major muscle mesh coverage','skin-only alpha blending',
                        'all muscle learning fields and source links','MSO1 skin occlusion header, hash and finite nondegenerate triangles',
                        'low-tier skin exact POSITION/NORMAL/index equality with standard tier',
                        'explicit systems and tissue/source concept metadata','historical trapezius fix and subsequent expansion lineage',
                        'explicitly enumerated genuine source connective-tissue additions',
                        'regional registration limited to Z-Anatomy supplements, indices preserved and Jacobians positive',
                        'skin occlusion file unchanged'],
              'limitsZh':['未验证真实 Android 帧率。','未进行医学专业审校或完整视觉验收。']}
    if manifest.get('surfaceFitManifest'):
        report['checks'].append('22 fascia/retinaculum meshes identical in both tiers, 10 adjacent muscles fitted, topology preserved')
    (ROOT/'manifests/model-validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
