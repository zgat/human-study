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
    parser.add_argument('--material', choices=('cutaway', 'eye', 'all'), default='all')
    args = parser.parse_args()
    compiler = args.matc.resolve()
    version = subprocess.check_output([str(compiler), '--version'], text=True).strip()
    if version != '78':
        raise SystemExit('Use matc from official Filament 1.78.0 to match the packaged runtime.')
    for name in ('cutaway', 'eye') if args.material == 'all' else (args.material,):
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
        'behaviorZh':'cutSign为±1时裁切指定外表面的半侧片元，含皮肤、肌肉和眼口表层；为0时供正常不透明皮肤使用。masked材质同步作用于颜色、深度、阴影和点选pass，保留shadowReceiver变体；PBR颜色、粗糙度及金属度由运行时指定，深部内脏、牙齿、骨骼及锚点坐标不变。',
        'limitationsZh':['没有生成切面填充或新增解剖组织；这是观察用半身剖露。',
                         '材质适用于当前无纹理、统一系统色的模型；纹理模型需另接材质属性。']}
    if name == 'eye':
        report.update(materialParameters=['cutSign'],
            behaviorZh='皮肤可见且同侧角膜、虹膜和巩膜完整时，按原模型虹膜中心显示眼白、棕色虹膜、瞳孔和高光。半身透视沿用正中矢状面裁切。',
            limitationsZh=['外观用于体表辨识，瞳孔和反光由材质模拟，未加入独立解剖部件。'])
    (ROOT/'manifests').mkdir(exist_ok=True)
    (ROOT/f'manifests/{name}-material.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report['output'],indent=2))


if __name__ == '__main__':
    main()
