#!/usr/bin/env python3
"""Compile the masked surface materials with the runtime-matching official matc 1.78.0."""
import argparse
import hashlib
import json
import platform
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--matc', type=Path, default=ROOT/'.tools/filament-1.78.0/filament/bin/matc')
    parser.add_argument('--material', choices=('cutaway', 'eye', 'lip', 'all'), default='all')
    args = parser.parse_args()
    compiler = args.matc.resolve()
    version = subprocess.check_output([str(compiler), '--version'], text=True).strip()
    if version != '78':
        raise SystemExit('Use matc from official Filament 1.78.0 to match the packaged runtime.')
    for name in ('cutaway', 'eye', 'lip') if args.material == 'all' else (args.material,):
        compile_material(compiler, version, name)


def compile_material(compiler, version, name):
    source = ROOT/f'tools/assets/{name}.mat'
    output = ROOT/f'app/src/main/assets/materials/{name}.filamat'
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [str(compiler), '-a', 'opengl', '-p', 'mobile', '-S', '-o', str(output), str(source)]
    subprocess.run(command, check=True)
    report = {'schemaVersion':1, 'filamentVersion':'1.78.0',
        'compiler':{'name':'matc', 'reportedMaterialVersion':version, 'sha256':sha(compiler),
                    'host':platform.system()+'/'+platform.machine(),
                    'officialMacArchive':{'url':'https://github.com/google/filament/releases/download/v1.78.0/filament-v1.78.0-mac.tgz',
                        'sha256':'dc2fbc7681998842e85ccc211ed1292b15631a97731fa49ef07c2698870ce9c5',
                        'digestSource':'https://github.com/google/filament/releases/expanded_assets/v1.78.0'}},
        'parameters':['-a','opengl','-p','mobile','-S'],
        'source':{'path':str(source.relative_to(ROOT)), 'sha256':sha(source)},
        'output':{'path':str(output.relative_to(ROOT)), 'bytes':output.stat().st_size, 'sha256':sha(output)},
        'coordinates':{'units':'metres','plane':'x=0 sagittal','left':'+X','right':'-X'},
        'materialParameters':['baseColorFactor','roughnessFactor','metallicFactor','cutSign'],
        'behaviorZh':'按正中面裁切选定的表面。保留侧有不透明皮肤时，对容易穿出的浅层软骨、胸骨体、剑突和结缔组织使用相反方向。颜色、深度、阴影和点选采用同一裁切规则。',
        'limitationsZh':['没有生成切面填充或新增解剖组织；这是观察用半身剖露。',
                         '材质适用于当前无纹理、统一系统色的模型；纹理模型需另接材质属性。']}
    if name == 'eye':
        report.update(materialParameters=['cutSign'],
            behaviorZh='皮肤可见且同侧角膜、虹膜和巩膜完整时，按原模型虹膜中心显示眼白、棕色虹膜、瞳孔和高光。半身透视沿用正中矢状面裁切。',
            limitationsZh=['外观用于体表辨识。体表着色器在睑缘内侧延伸眼白，解剖网格和锚点不变。'])
    elif name == 'lip':
        report.update(materialParameters=['cutSign'],
            behaviorZh='在皮肤视图中对原始口唇网格使用连续的表面颜色和唇缝明暗。半身透视沿正中面裁切。',
            limitationsZh=['唇缝明暗仅用于体表辨识。隐藏皮肤后按原网格和解剖材质显示。'])
    (ROOT/'manifests').mkdir(exist_ok=True)
    (ROOT/f'manifests/{name}-material.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report['output'],indent=2))


if __name__ == '__main__':
    main()
