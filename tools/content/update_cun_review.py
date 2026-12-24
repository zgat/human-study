#!/usr/bin/env python3
"""Attach a fresh engineering audit to point details without altering anchors/routes."""
from pathlib import Path
import argparse
import copy
import hashlib
import json

ROOT=Path(__file__).resolve().parents[2]
NOTICES={
 'gb22':'按模型第4肋间定位。腋部皮肤与上臂相连，腋中线以胸壁侧可见折沿近似。',
 'gb23':'按模型第4肋间定位，从渊腋沿皮肤向前26毫米。腋中线仍待专业标定。',
 'gb31':'股骨近端外侧突起及髌尖平面分别近似大转子与腘横纹，按股外侧19寸换算。',
 'gb32':'股骨近端外侧突起及髌尖平面分别近似大转子与腘横纹，按股外侧19寸换算。',
 'lr7':'从阴陵泉向后取小腿内侧比例尺的投影距离，局部体表寸距仍待校准。',
 'extra-jianqian':'以模型腋前标志至肘部的9寸比例换算。腋前皱襞尽端仍待专业标定。',
 'gb24':'模型缺少独立的第8肋软骨，使用第7、8肋前端邻近高度作教学参考。',
}

def update(report_path):
 path=ROOT/'app/src/main/assets/content/acupoints.json'
 data=json.loads(path.read_text());before=copy.deepcopy(data)
 report=json.loads(report_path.read_text());reviews={e['id']:e for e in report['entries']}
 if len(reviews)!=226:raise ValueError('Expected all 226 cun entries; refuse a partial review export')
 for point in data['points']:
  review=reviews.get(point['id'])
  if review is not None:
   expected={i['instanceId']:i['positionMetres'] for i in review['instances']}
   actual={i['id']:i['anchor']['position'] for i in point['instances']}
   if actual!=expected:raise ValueError('Stale coordinates in review: '+point['id'])
   if review.get('locationZh',point['locationZh'])!=point['locationZh']:raise ValueError('Stale location text: '+point['id'])
   text=review['appReviewZh'].strip()
   if not text:raise ValueError('Missing review summary: '+point['id'])
   point['cunReviewZh']=text
  if point['id'] in NOTICES:point['coordinateNoticeZh']=NOTICES[point['id']]
 # Only these optional detail fields are allowed to change.
 stripped=copy.deepcopy(data)
 for old,new in zip(before['points'],stripped['points']):
  for key in ('cunReviewZh','coordinateNoticeZh'):
   if key in old:new[key]=old[key]
   else:new.pop(key,None)
 if stripped!=before:raise AssertionError('Review export changed point identity/content/geometry')
 output=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
 temporary=path.with_suffix('.json.tmp');temporary.write_text(output);temporary.replace(path)
 print('Attached',len(reviews),'point-detail reviews; all coordinates and other fields preserved; sha256',hashlib.sha256(output.encode()).hexdigest())

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('report',type=Path);args=parser.parse_args();update(args.report)
