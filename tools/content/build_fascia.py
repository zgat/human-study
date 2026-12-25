#!/usr/bin/env python3
"""Build research-backed, non-directional fascial relations on actual GLB triangles.
Python standard library only. Re-run after the final standard/low model rebuild.
The reference regions remain provisional; no clinical target is generated.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import heapq
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'app/src/main/assets'
SIDES = ('right', 'left')
ZH = {'right': '右侧', 'left': '左侧'}
IDS = {
    'right': {'ld': 'ZA_172472462', 'tlf': 'ZA_390108657', 'gm': 'FJ1418', 'at': 'FJ1405',
              'heel': 'FJ3360', 'pa': 'ZA_753149753', 'bf': 'FJ1395', 'hip': 'FJ3152',
              'calf': 'FJ1397', 'itb': 'FJ1423', 'tfl': 'FJ1438', 'pl': 'FJ1502', 'fr': 'FJ1471',
              'tra': 'ZA_795120383', 'tlfm': 'ZA_258389767'},
    'left': {'ld': 'ZA_817053160', 'tlf': 'ZA_655962380', 'gm': 'FJ1418M', 'at': 'FJ1405M',
             'heel': 'FJ3256', 'pa': 'ZA_375911140', 'bf': 'FJ1395M', 'hip': 'FJ3288',
             'calf': 'FJ1397M', 'itb': 'FJ1423M', 'tfl': 'FJ1438M', 'pl': 'FJ1502M', 'fr': 'FJ1471M',
             'tra': 'ZA_881393607', 'tlfm': 'ZA_286507229'}
}


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def add(a, b): return tuple(x+y for x,y in zip(a,b))
def sub(a, b): return tuple(x-y for x,y in zip(a,b))
def mul(a, x): return tuple(v*x for v in a)
def dot(a, b): return sum(x*y for x,y in zip(a,b))
def norm(a): return math.sqrt(dot(a,a))
def unit(a): return mul(a, 1/max(norm(a), 1e-20))
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def rounded(a): return [round(v,10) for v in a]


class Model:
    def __init__(self, path):
        self.path=path; self.sha256=digest(path); self.raw=path.read_bytes()
        assert self.raw[:4]==b'glTF'
        length=struct.unpack_from('<I',self.raw,12)[0]
        self.doc=json.loads(self.raw[20:20+length]); self.blob=memoryview(self.raw)[28+length:]
        self.nodes={n['name']:n for n in self.doc['nodes'] if 'mesh' in n}; self.cache={}
    def accessor(self,index):
        a=self.doc['accessors'][index]; v=self.doc['bufferViews'][a['bufferView']]
        width={'VEC3':3,'SCALAR':1}[a['type']]; fmt={5123:'H',5125:'I',5126:'f'}[a['componentType']]
        stride=v.get('byteStride',struct.calcsize(fmt)*width)
        offset=v.get('byteOffset',0)+a.get('byteOffset',0)
        rows=[struct.unpack_from('<'+fmt*width,self.blob,offset+i*stride) for i in range(a['count'])]
        return rows if width>1 else [r[0] for r in rows]
    def mesh(self,key):
        if key in self.cache:return self.cache[key]
        node=self.nodes[key]
        assert not any(k in node for k in ('matrix','translation','rotation','scale')), 'Expected baked world coordinates'
        primitive=self.doc['meshes'][node['mesh']]['primitives'][0]
        assert primitive.get('mode',4)==4
        vertices=self.accessor(primitive['attributes']['POSITION']); indices=self.accessor(primitive['indices'])
        normals=self.accessor(primitive['attributes']['NORMAL']) if 'NORMAL' in primitive['attributes'] else None
        faces=[tuple(indices[i:i+3]) for i in range(0,len(indices),3)]
        lo=tuple(min(v[i] for v in vertices) for i in range(3)); hi=tuple(max(v[i] for v in vertices) for i in range(3))
        centers=[mul(add(add(vertices[f[0]],vertices[f[1]]),vertices[f[2]]),1/3) for f in faces]
        geometry_hash=hashlib.sha256(json.dumps([vertices,faces],separators=(',',':')).encode()).hexdigest()
        result={'vertices':vertices,'faces':faces,'normals':normals,'lo':lo,'hi':hi,'centers':centers,'sha256':geometry_hash}
        self.cache[key]=result;return result


def seed(mesh, fx, fy, fz):
    return tuple(a+(b-a)*f for a,b,f in zip(mesh['lo'],mesh['hi'],(fx,fy,fz)))


def sample(model,key,index,barycentric=None):
    mesh=model.mesh(key)
    face=mesh['faces'][index]; a,b,c=[mesh['vertices'][i] for i in face]
    face_normal=cross(sub(b,a),sub(c,a))
    assert norm(face_normal)>1e-12,(key,index,'degenerate target triangle')
    weights=[1/3,1/3,1/3] if barycentric is None else barycentric
    normal=unit(tuple(sum(mesh['normals'][i][j]*weight for i,weight in zip(face,weights)) for j in range(3))) if mesh['normals'] else unit(face_normal)
    # Keep the original centroid arithmetic byte-for-byte for the 20 preserved targets.
    if barycentric is None:
        normal=unit(tuple(sum(mesh['normals'][i][j] for i in face) for j in range(3))) if mesh['normals'] else unit(face_normal)
        position=mesh['centers'][index]
    else:position=tuple(sum(mesh['vertices'][i][j]*weight for i,weight in zip(face,weights)) for j in range(3))
    return {'position':position,'normal':normal,'sourceGeometry':{
        'sourceModel':'models/body-standard.glb','modelSha256':model.sha256,'meshGeometrySha256':mesh['sha256'],
        'nodeName':key,'primitiveIndex':0,'triangleIndex':index,'vertexIndices':list(face),
        'indexBase':0,'barycentric':weights}}


def pick(model,key,wanted,predicate=None):
    mesh=model.mesh(key)
    candidates=[i for i,p in enumerate(mesh['centers']) if predicate is None or predicate(p,mesh)]
    if not candidates:raise ValueError('Anatomical candidate region empty: '+key)
    index=min(candidates,key=lambda i:dot(sub(mesh['centers'][i],wanted),sub(mesh['centers'][i],wanted)))
    return sample(model,key,index)


def target(model,key,tid,name,description,side,wanted,predicate,rule,view='body',radius=.012):
    selected=pick(model,key,wanted,predicate)
    selected['sourceGeometry']['selectionRuleZh']=rule
    return {'id':tid,'nameZh':name+'连接参考区','position':rounded(selected['position']),
        'normal':rounded(selected['normal']),'structureIds':[key],'descriptionZh':description+
        '位置取自该模型真实三角面内的代表点，仅表示邻近参考区，尚未完成专业解剖定位审校。',
        'side':side,'viewId':view,'reviewStatus':'provisional','regionRadiusM':radius,
        'sourceGeometry':selected['sourceGeometry']}


def source(sid,title,url,year,kind,note):
    return {'id':sid,'title':title,'url':url,'year':year,'evidenceType':kind,'noteZh':note}


SOURCES={
 'vleeming1995':source('vleeming1995','The posterior layer of the thoracolumbar fascia. Its function in load transfer from spine to legs',
    'https://pubmed.ncbi.nlm.nih.gov/7701385/',1995,'cadaver_anatomy_and_loading',
    '10具人体标本的尸解与牵拉观察，报告后层位移及部分跨侧张力传递；不是活体个体的完整力场。'),
 'carvalhais2013':source('carvalhais2013','Myofascial force transmission between the latissimus dorsi and gluteus maximus muscles: an in vivo experiment',
    'https://pubmed.ncbi.nlm.nih.gov/23394717/',2013,'human_in_vivo_indirect_mechanics',
    '37名受试者；改变背阔肌张力后，对侧髋被动角度或刚度发生变化。髋变量是间接指标，未逐点测量筋膜内力矢量。'),
 'stecco2013':source('stecco2013','Plantar fascia anatomy and its relationship with Achilles tendon and paratenon',
    'https://pubmed.ncbi.nlm.nih.gov/24028383/',2013,'cadaver_histology_and_imaging',
    '尸解、组织学及影像研究支持跟骨周围腱周膜、骨膜与足底腱膜的关系；不能概括为所有成人跟腱主体直接连续成足底腱膜。'),
 'erdemir2004':source('erdemir2004','Dynamic loading of the plantar aponeurosis in walking',
    'https://pubmed.ncbi.nlm.nih.gov/14996881/',2004,'cadaver_dynamic_gait_simulation',
    '7只尸体足的步态模拟测到足底腱膜张力与跟腱力相关。动态负荷结果不能作为本静态模型的真实力值或方向。'),
 'wingerden1993':source('wingerden1993','A functional-anatomical approach to the spine-pelvis mechanism: interaction between the biceps femoris muscle and the sacrotuberous ligament',
    'https://pubmed.ncbi.nlm.nih.gov/20058466/',1993,'cadaver_anatomy_and_loading',
    '对股二头肌腱施力会影响骶结节韧带张力；研究不提供适用于所有人的固定临床靶点。'),
 'miguelperez2024':source('miguelperez2024','Anatomical Relationships of the Proximal Attachment of the Hamstring Muscles with Neighboring Structures',
    'https://doi.org/10.3390/diagnostics14161725',2024,'cadaver_ultrasound_and_histology',
    '66具冷冻标本的97侧半骨盆，经超声、尸解与组织学研究辨认近端腘绳肌邻接组织。骶结节韧带浅层与股二头肌长头的连续关系不等于个体治疗点。'),
 'stecco2013gluteus':source('stecco2013gluteus','The anatomical and functional relation between gluteus maximus and fascia lata',
    'https://pubmed.ncbi.nlm.nih.gov/24139012/',2013,'cadaver_anatomy',
    '6具尸体的解剖研究观察到臀大肌向阔筋膜、髂胫束的广泛附着；支持结构连续关系，未测得当前模型的实际受力。'),
 'birnbaum2004':source('birnbaum2004','Anatomical and biomechanical investigations of the iliotibial tract',
    'https://pubmed.ncbi.nlm.nih.gov/15378277/',2004,'cadaver_anatomy_and_mechanics',
    '18具未固定尸体的解剖与力学研究报告阔筋膜张肌插入髂胫束，后者分浅深层；此处仅表示连接关系，不把研究工况下的力值赋予静态模型。'),
 'stecco2007palmaris':source('stecco2007palmaris','Tendinous muscular insertions onto the deep fascia of the upper limb. First part: anatomical study',
    'https://pubmed.ncbi.nlm.nih.gov/17574470/',2007,'cadaver_anatomy',
    '30条上肢尸解观察掌长肌向腕屈肌支持带及鱼际表面筋膜的腱性扩展；当前显示支持带邻区，并提供掌腱膜网格供观察，远端扩展纤维和鱼际筋膜尚未独立建模。'),
 'barker2007anatomy':source('barker2007anatomy','The middle layer of lumbar fascia and attachments to lumbar transverse processes: implications for segmental control and fracture',
    'https://pubmed.ncbi.nlm.nih.gov/17924150/',2007,'cadaver_anatomy',
    '18具尸体的双侧解剖观察中层外侧与腹横肌腱膜、肌束连续；当前网格未细分附着纤维和全部腱膜。'),
 'barker2004':source('barker2004','Tensile transmission across the lumbar fasciae in unembalmed cadavers: effects of tension to various muscular attachments',
    'https://pubmed.ncbi.nlm.nih.gov/14722403/',2004,'cadaver_loading',
    '8具未固定尸体在10N肌附着处牵拉下，用L3测力及标记位移观察到腹横肌向腰筋膜中层和后层的张力传递；示意分支不是个体力矢量或定量力场。')
}


def evidence_record(eid,kind,sources,scope,sample,conditions,measurement,limits,paths):
    return {'id':eid,'kind':kind,'sourceIds':sources,'scopeZh':scope,'sampleZh':sample,
        'conditionsZh':conditions,'measurementZh':measurement,'limitationsZh':limits,'relatedPathIds':paths}


def attach_evidence(connections):
    """Keep the study claim separate from the geometry used to locate it.

    Related paths are local relationship schematics, not reconstructed specimen
    fibres. Context paths deliberately have no study-evidence attribution.
    """
    records={
      'latissimus-thoracolumbar-contralateral-gluteus':[
        ('ld-tlf-anatomy','anatomical_continuity',['vleeming1995'],
         '胸腰筋膜后层及其与背阔肌、臀大肌的附着关系。','10具人体标本。',
         '固定尸体后层的浅、深板解剖；肉眼检查及栅格摄影。',
         '直接观察后层分板及肌肉附着；为连接提供形态学基础。',
         '形态连续不能单独确定活体传力大小，也未把模型中整条跨侧折线逐点证实为纤维。',None),
        ('ld-tlf-loading','experimental_loading',['vleeming1995'],
         '肌附着牵拉与胸腰筋膜后层位移、部分下腰部跨侧响应。','同一研究的10具人体标本。',
         '在固定尸体上牵拉相关肌肉以模拟作用，使用栅格摄影观察筋膜标记。',
         '测到后层位移；研究报告下腰部的跨侧响应，未在每处直接测量内力矢量。',
         '尸体模拟牵拉与静态位移观察不能外推为所有活体姿势的完整传力路线。',None),
        ('ld-tlf-human','human_indirect_observation',['carvalhais2013'],
         '背阔肌张力改变时的对侧髋被动力学变量。','37名纳入分析的健康受试者。',
         '对照、被动牵张背阔肌、主动收缩三种条件；等速测力仪测试髋旋转，肌电监测肌肉活动。',
         '间接测量髋静息角和被动刚度；主动条件改变两者，被动条件改变静息角而未改变刚度。',
         '关节变量支持力学耦合解释，但不能排定唯一传递组织，未直接测量每段筋膜内力。',None)],
      'achilles-calcaneal-region-plantar-aponeurosis':[
        ('heel-anatomy','anatomical_continuity',['stecco2013'],
         '跟腱腱周膜经跟骨骨膜与足底腱膜的关系。','12只未固定尸体足；尸解及组织学。',
         '分离足底腱膜并取样染色，观察跟骨周围连接。',
         '直接观察足底腱膜与跟腱腱周膜经骨膜的联系，而非跟腱主体的统一直接延续。',
         '此模型缺独立腱周膜和跟骨骨膜网格；骨面参考区不能代替这些软组织。',None),
        ('heel-loading','experimental_loading',['erdemir2004'],
         '步态支撑期跟腱力与足底腱膜张力的关联。','7只尸体足。',
         '重现胫骨运动及地面反力，给足外在肌腱施力以模拟步态支撑期。',
         '用校准后的光纤传感器输出估计足底腱膜力，并同步记录施加的肌腱力；两者存在相关。',
         '尸体动态模拟不等于活体实测；足部多组织参与负荷，不能据相关性指定一根直接纤维路线。',None),
        ('heel-human-imaging','human_indirect_observation',['stecco2013'],
         '跟腱影像异常与足底腱膜、腱周膜厚度的关系。','52例有非特异性踝足疼痛者的MRI。',
         '按是否存在跟腱退变或炎症影像表现分组，测量足底腱膜及腱周膜厚度。',
         '影像厚度存在组间差异和相关；这是形态学间接观察，未测量传力。',
         '有症状样本的影像关联不能证明因果、力的方向或适用于健康人群的治疗点。',None)],
      'biceps-long-head-ischial-sacrotuberous-region':[
        ('hamstring-anatomy','anatomical_continuity',['miguelperez2024'],
         '股二头肌长头近端与骶结节韧带等邻接组织的连续关系。','66具冷冻保存标本的97侧坐骨结节与腘绳肌近端；另有分组超声、切片和组织学。',
         '标本超声、分层尸解及组织学比较近端附着与周围结缔组织。',
         '直接形态观察支持长头与骶结节韧带的连续，并描述其分层。',
         '标本结构关系存在变异；本模型缺独立骶结节韧带，不能把坐骨骨面线视为韧带纤维。',None),
        ('hamstring-loading','experimental_loading',['wingerden1993'],
         '模拟股二头肌力时骶结节韧带张力的响应。','人体解剖标本；可核对摘要未列出样本量。',
         '对股二头肌腱施力以模拟肌肉作用，观察骶结节韧带张力变化。',
         '实验报告肌腱施力会影响韧带张力；当前摘要未给出完整测力设置，图谱不补造参数。',
         '不能外推到所有个体或姿势；这条参考线终止于骨面邻区，缺失韧带未被重建。',None)],
      'gluteus-maximus-iliotibial-tract':[
        ('gm-itb-anatomy','anatomical_continuity',['stecco2013gluteus'],
         '臀大肌向阔筋膜、髂胫束及外侧肌间隔的附着。','6具尸体，4男2女，平均69岁。',
         '逐层解剖臀大肌远端，比较筋膜性与骨性附着。',
         '直接观察广泛筋膜附着及与髂胫束的形态连续。',
         '该解剖研究未测量当前模型中的力或传力比例；形态解释不能作为定量力学结果。',None)],
      'tensor-fasciae-latae-iliotibial-tract':[
        ('tfl-itb-anatomy','anatomical_continuity',['birnbaum2004'],
         '阔筋膜张肌附着于髂胫束，以及髂胫束深浅分层。','18具未固定尸体。',
         '解剖髋关节及髂胫束与周围结构。',
         '直接观察阔筋膜张肌插入及髂胫束分层。',
         '现有髂胫束网格未分出研究中的各层；邻接参考点不等于完整附着边界。',None),
        ('tfl-itb-loading','experimental_loading',['birnbaum2004'],
         '髂胫束材料力学及髋位改变时大转子邻区的负荷。','同研究18具未固定尸体；另在12名患者术中核对大转子处负荷。',
         '单轴拉伸、不同髋外展内收位的束下传感器及测力假体；术中测量用于局部核对。',
         '直接测量组织载荷—变形及局部负荷；与阔筋膜张肌附着相关的组织具承载能力。',
         '没有沿当前两点折线逐段测力；材料及术中工况不能定义通用的全身力线。',None)],
      'palmaris-longus-flexor-retinaculum':[
        ('palmaris-anatomy','anatomical_continuity',['stecco2007palmaris'],
         '掌长肌腱向腕屈肌支持带和鱼际表面筋膜的扩展。','30条上肢标本。',
         '尸解辨认上肢肌腱向深筋膜的插入和扩展。',
         '直接观察掌长肌远端扇形扩展及支持带、鱼际筋膜邻接关系。',
         '本文此连接的展示依据为形态观察；张力维持是作者的机制假说，不能当作此静态网格的实测力场。',None)],
      'transversus-abdominis-thoracolumbar-fascia':[
        ('tra-tlf-middle-anatomy','anatomical_continuity',['barker2007anatomy'],
         '腹横肌与腰筋膜中层、腰椎横突的附着连续。','18具固定尸体。',
         '解剖并测量中层厚度、纤维角、宽度和横突附着。',
         '直接观察中层与腹横肌的连续及横突附着。',
         '这条形态证据仅关联中层分支；不能借它单独证明后层分支或本模型未拆分的微细腱膜。','middle'),
        ('tra-tlf-loading','experimental_loading',['barker2004'],
         '腹横肌附着牵拉时腰筋膜中层和后层的张力与位移响应。','8具未固定尸体。',
         '肌附着处施加10 N牵拉；L3处测力并拍摄筋膜标记位移。',
         '直接测量局部张力并观察位移；腹横肌牵拉可影响中层及后层。',
         '10 N为原实验工况，未赋给当前静态模型；两条分支不表示同一纤维，也未给出全身传力比例。',None)]}
    for connection in connections:
        relation_paths=[p for p in connection['paths'] if p['kind']=='unoriented_connection_schematic']
        evidence=[]
        for row in records[connection['id']]:
            *fields,restrict=row
            related=[p['id'] for p in relation_paths if restrict is None or p['id'].endswith('-'+restrict)]
            evidence.append(evidence_record(*fields,related))
        connection['evidenceReferences']=evidence
        for local_path in connection['paths']:
            context=local_path['kind']=='anatomical_context_schematic'
            local_path['evidenceIds']=[] if context else [e['id'] for e in evidence if local_path['id'] in e['relatedPathIds']]
            local_path['meaningZh']='组织范围辅助线（非力线）' if context else '文献连接关系示意（非实测受力路径）'


def consensus_basis():
    return {
      'approach':'anatomy_first_with_local_study_evidence',
      'summaryZh':'依据已命名的真实筋膜解剖及逐段研究关系组织图谱。命名建议和运动医学共识没有给出统一的全身力线路线与节点；本图不建立这类标准。',
      'sourcePolicyZh':'研究类型分别说明观察了什么、样本与条件、可支持的局部结论和限制；分类不代表强弱评级。人体间接观察不等同直接测力。',
      'coordinatePolicyZh':'连接折线连接模型参考区；组织范围辅助线沿模型曲面采样。两者都不是实验纤维重建、方向箭头或有限元力场。',
      'references':[
        {'id':'frs-nomenclature','title':'Fascia Research Society: Fascia Nomenclature','url':'https://fasciaresearchsociety.org/science-research/fascia-nomenclature','role':'society_terminology_recommendation','noteZh':'区分可解剖分离的筋膜与广义筋膜系统；提供定义，不提供全身力线路线或坐标。'},
        {'id':'fnc2019','title':'Fascial nomenclature: Update on related consensus process','url':'https://pubmed.ncbi.nlm.nih.gov/31183880/','year':2019,'role':'terminology_consensus_process','noteZh':'报告FNC的Delphi命名建议；正式建议的范围是两个定义，不能把作者其余讨论视为学会统一声明。'},
        {'id':'connect2018','title':'Fascial tissue research in sports medicine: from molecules to tissue adaptation, injury and diagnostics: consensus statement','url':'https://pubmed.ncbi.nlm.nih.gov/30072398/','year':2018,'role':'sports_medicine_consensus_statement','noteZh':'讨论筋膜结构、适应及传力机制和研究需求；不能据此认定静态模型具有统一全身力场。'},
        {'id':'stecco2025proposal','title':'Towards a comprehensive definition of the human fascial system','url':'https://doi.org/10.1111/joa.14212','year':2025,'role':'definition_proposal_not_universal_standard','noteZh':'提出广义筋膜系统分类方案；作为正在讨论的提案列示，不当作已统一的解剖标准。'},
        {'id':'neumann2026discussion','title':'Fascia, Eh. What Is It? What Is It Good for?','url':'https://pubmed.ncbi.nlm.nih.gov/41277747/','year':2026,'role':'critical_nomenclature_discussion','noteZh':'继续讨论定义边界和候选组织；说明争议仍在，不是全身力线标准。'}]}


def geometry_identity(connections):
    """Hash semantic geometry, independent of container hash or explanatory text."""
    def geom(g):return {k:g[k] for k in ('nodeName','primitiveIndex','triangleIndex','vertexIndices','indexBase','barycentric','meshGeometrySha256')}
    targets=[{k:t[k] for k in ('id','position','normal','structureIds')}|{'sourceGeometry':geom(t['sourceGeometry'])}
             for c in connections for t in c['targets']]
    paths=[{k:p[k] for k in ('id','side','kind','points','normals','targetIds')}|
           {'sourceGeometrySamples':[geom(g) for g in p['sourceGeometrySamples']]}
           for c in connections for p in c['paths']]
    def sha(rows):return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    # An unrelated vertex move changes the whole mesh digest. Track positions,
    # normals, triangle references and weights separately from that digest.
    result={'first20TargetsSha256':sha(targets[:20]),'all38TargetsSha256':sha(targets),'all48PathsSha256':sha(paths)}
    for path in paths:
        for source in path['sourceGeometrySamples']:
            del source['meshGeometrySha256']
    result['all48PathBindingsSha256']=sha(paths)
    return result


def validate_evidence(connections):
    counts={kind:0 for kind in ('anatomical_continuity','experimental_loading','human_indirect_observation')}
    for connection in connections:
        sources={s['id'] for s in connection['sourceRefs']}
        paths={p['id']:p for p in connection['paths']}
        evidence={e['id']:e for e in connection['evidenceReferences']}
        assert len(evidence)==len(connection['evidenceReferences'])
        for e in evidence.values():
            assert e['kind'] in counts and e['sourceIds'] and set(e['sourceIds'])<=sources
            assert all(e[k].strip() for k in ('scopeZh','sampleZh','conditionsZh','measurementZh','limitationsZh'))
            assert e['relatedPathIds'] and set(e['relatedPathIds'])<=paths.keys()
            assert all(paths[pid]['kind']=='unoriented_connection_schematic' for pid in e['relatedPathIds'])
            counts[e['kind']]+=1
        for pid,p in paths.items():
            assert set(p['evidenceIds'])<=evidence.keys()
            if p['kind']=='anatomical_context_schematic':
                assert not p['evidenceIds'] and p['meaningZh']=='组织范围辅助线（非力线）'
            else:
                assert p['evidenceIds'] and '非实测受力路径' in p['meaningZh']
                assert set(p['evidenceIds'])=={e['id'] for e in evidence.values() if pid in e['relatedPathIds']}
    return counts


def path(pid,side,targets):
    return {'id':pid,'side':side,'points':[t['position'] for t in targets],'targetIds':[t['id'] for t in targets],
        'normals':[t['normal'] for t in targets],'sourceGeometrySamples':[t['sourceGeometry'] for t in targets],
        'kind':'unoriented_connection_schematic','reviewStatus':'provisional',
        'notAForceVector':True,'direction':None,'forceMagnitude':None,
        'descriptionZh':'连接参考区之间的无方向关系示意；折线不表示完整组织走向、纤维方向或实际受力路径。'}


def route_bridge(item,model,low):
    """Keep the four real triangle bindings separate from the clearance guides."""
    a,b,c,d=item['points']
    item['referencePoints']=item['points']
    guide=[]
    if item['id'].startswith('heel-'):
        key=IDS[item['side']]['heel']
        # Fan of rays through the two calcaneal reference patches. Use the
        # outermost hit in either LOD, not the chord through the calcaneus.
        meshes=[m.mesh(key) for m in (model,low)]
        center=seed(meshes[0],.5,.43,.40)
        for i in range(31):
            direction=unit(sub(add(mul(b,1-i/30),mul(c,i/30)),center))
            radius=0.
            for mesh in meshes:
                for face in mesh['faces']:
                    p,q,r=(mesh['vertices'][k] for k in face)
                    e,f=sub(q,p),sub(r,p)
                    h=cross(direction,f);det=dot(e,h)
                    if abs(det)<1e-15: continue
                    s=sub(center,p);u=dot(s,h)/det
                    if u<0 or u>1: continue
                    k=cross(s,e);v=dot(direction,k)/det
                    if v>=0 and u+v<=1: radius=max(radius,dot(f,k)/det)
            assert radius>0
            guide.append(rounded(add(center,mul(direction,radius+.0012))))
        item['displayMethod']='dual-lod-calcaneal-envelope'
    else:
        for i in range(33):
            t=i/32
            p=add(mul(b,1-t),mul(c,t))
            guide.append(rounded((p[0],p[1],p[2]-.014*math.sin(math.pi*t)**2)))
        item['displayMethod']='posterior-lumbar-clearance'
    item['points']=[a,*guide,d]
    item['descriptionZh']='沿骨外侧绕行的无方向示意。参考位置绑定真实网格，中间引导点只用于避开骨组织。'
    return item


def tighten_surface_corridor(mesh,walk):
    """Shorten the fixed triangle corridor by moving crossings only along real edges.

    Each variable is one edge parameter in [0,1]. The sum of adjacent segment
    lengths is convex in that variable. Coordinate descent never moves a crossing
    outside its shared edge, so consecutive crossings remain in one real triangle.
    """
    edges=[]
    for a,b in zip(walk,walk[1:]):
        shared=set(mesh['vertices'][i] for i in mesh['faces'][a]) & set(mesh['vertices'][i] for i in mesh['faces'][b])
        assert len(shared)>=2,(a,b,'surface walk faces do not share an edge')
        edges.append(sorted(shared)[:2])
    parameters=[.5]*len(edges)
    positions=[mesh['centers'][walk[0]]]+[mul(add(*edge),.5) for edge in edges]+[mesh['centers'][walk[-1]]]
    center_length=sum(norm(sub(mesh['centers'][a],mid))+norm(sub(mid,mesh['centers'][b]))
        for a,b,mid in zip(walk,walk[1:],positions[1:-1]))
    before=sum(norm(sub(a,b)) for a,b in zip(positions,positions[1:]))
    sweeps=0
    for sweep in range(36):
        greatest_change=0.
        # Alternate sweep direction to avoid favouring one anatomical endpoint.
        order=range(len(edges)) if sweep%2==0 else range(len(edges)-1,-1,-1)
        for index in order:
            edge=edges[index];delta=sub(edge[1],edge[0]);prev=positions[index];next_point=positions[index+2]
            def position(t):return add(edge[0],mul(delta,t))
            def cost(t):
                point=position(t)
                return norm(sub(prev,point))+norm(sub(next_point,point))
            lo=0.;hi=1.
            for _ in range(30):
                left=(2*lo+hi)/3;right=(lo+2*hi)/3
                if cost(left)<=cost(right):hi=right
                else:lo=left
            candidates=(parameters[index],0.,1.,(lo+hi)/2)
            t=min(candidates,key=cost);point=position(t)
            greatest_change=max(greatest_change,norm(sub(point,positions[index+1])))
            parameters[index]=t;positions[index+1]=point
        sweeps=sweep+1
        if greatest_change<1e-7:break
    after=sum(norm(sub(a,b)) for a,b in zip(positions,positions[1:]))
    assert after<=before+1e-12 and after<=center_length+1e-12
    assert positions[0]==mesh['centers'][walk[0]] and positions[-1]==mesh['centers'][walk[-1]]
    return edges,parameters,{'method':'shared_edge_constrained_coordinate_descent','sweeps':sweeps,
        'fixedEndpoints':True,'beforeCenterWalkLengthM':center_length,'beforeEdgeMidpointLengthM':before,
        'afterEdgeStringLengthM':after,'lengthReductionM':center_length-after,
        'maximumOffSurfaceDisplacementM':0.}


# Triangles carrying the 0.5.11 calf guides. Fitting the medial edge changes
# bounding-box seeds and the shortest graph path, even on an unchanged strip.
CALF_GUIDES = {
    'FJ1397': [205,196,173,174,155,135,70,54,44,31,10,15,6,2],
    'FJ1397M': [322,306,292,264,176,225,220,195,141,140,117,88,60,40,30,25,10],
}


def surface_context(model,key,pid,side,start,end,rule):
    """Walk connected, genuine triangles; samples remain real surface barycentres.

    This connected surface walk is a display aid for tissue extent, NOT a reconstruction
    of fibre orientation. Exact-position edge keys bridge GLB normal seams without
    welding nearby distinct vertices or crossing disconnected anatomical surfaces.
    """
    mesh=model.mesh(key); first=start['sourceGeometry']['triangleIndex']; last=end['sourceGeometry']['triangleIndex']
    if 'neighbors' not in mesh:
        edges={};neighbors=[set() for _ in mesh['faces']]
        for index,face in enumerate(mesh['faces']):
            for a,b in ((face[0],face[1]),(face[1],face[2]),(face[2],face[0])):
                edge=tuple(sorted((mesh['vertices'][a],mesh['vertices'][b])))
                for other in edges.get(edge,()):neighbors[index].add(other);neighbors[other].add(index)
                edges.setdefault(edge,[]).append(index)
        mesh['neighbors']=neighbors
    # The source atlas preserves separate muscle slips/sheets. Do not invent a bridge
    # across disconnected pieces. Keep the attachment end, and resolve the other
    # extent sample onto the same genuine connected sheet.
    component=set();pending=[last]
    while pending:
        current=pending.pop()
        if current in component:continue
        component.add(current);pending.extend(mesh['neighbors'][current]-component)
    requested_first=first
    if first not in component:
        first=min(component,key=lambda index:norm(sub(mesh['centers'][index],start['position'])))
    if key in CALF_GUIDES:
        walk=CALF_GUIDES[key]
        assert (first,last)==(walk[0],walk[-1])
        assert all(b in mesh['neighbors'][a] for a,b in zip(walk,walk[1:]))
    else:
        queue=[(0.,first)]; distances={first:0.};previous={}
        while queue:
            distance,current=heapq.heappop(queue)
            if distance!=distances[current]:continue
            if current==last:break
            for other in sorted(mesh['neighbors'][current]):
                candidate=distance+norm(sub(mesh['centers'][current],mesh['centers'][other]))
                if candidate<distances.get(other,float('inf')):
                    distances[other]=candidate;previous[other]=current;heapq.heappush(queue,(candidate,other))
        if last not in distances:raise ValueError(f'Disconnected context endpoints: {key}/{pid}')
        walk=[last]
        while walk[-1]!=first:walk.append(previous[walk[-1]])
        walk.reverse()
    edges,parameters,optimization=tighten_surface_corridor(mesh,walk)
    # Tighten a string through shared edges, with its ends fixed at the same actual
    # face centres. Every segment remains inside a common real triangle. No free
    # 3D spline, screen-space smoothing or inferred anatomical fibre is generated.
    samples=[sample(model,key,walk[0])]
    center_weights=[1/3,1/3,1/3]
    def append_segment(index,from_weights,to_weights):
        begin=sample(model,key,index,from_weights);end=sample(model,key,index,to_weights)
        if norm(sub(begin['position'],end['position']))<1e-12:return
        pieces=max(1,math.ceil(norm(sub(begin['position'],end['position']))/.008))
        for step in range(1,pieces+1):
            fraction=step/pieces
            weights=[a+(b-a)*fraction for a,b in zip(from_weights,to_weights)]
            samples.append(sample(model,key,index,weights))
    def crossing_weights(face,edge,t):
        return [(1-t if mesh['vertices'][i]==edge[0] else t if mesh['vertices'][i]==edge[1] else 0.)
            for i in face]
    for index,triangle in enumerate(walk):
        face=mesh['faces'][triangle]
        enter=center_weights if index==0 else crossing_weights(face,edges[index-1],parameters[index-1])
        leave=center_weights if index==len(walk)-1 else crossing_weights(face,edges[index],parameters[index])
        append_segment(triangle,enter,leave)
    for item in samples:item['sourceGeometry']['selectionRuleZh']=rule
    return {'id':pid,'side':side,'points':[rounded(s['position']) for s in samples],
        'normals':[rounded(s['normal']) for s in samples],
        'sourceGeometrySamples':[s['sourceGeometry'] for s in samples],
        'targetIds':[],'structureIds':[key],'kind':'anatomical_context_schematic','reviewStatus':'provisional',
        'notAForceVector':True,'direction':None,'forceMagnitude':None,
        'connectedSurfaceTriangles':len(component),
        'surfaceOptimization':optimization,
        'startResolutionShiftM':norm(sub(mesh['centers'][first],mesh['centers'][requested_first])),
        'endpointPolicyZh':'保持末端参考面；近端范围候选若位于另一独立肌束或薄片，只在末端所属真实连通曲面内重新取最近面，不跨缺口补线。',
        'surfaceWalkTriangleCount':len(walk),'sampleSpacingPolicyZh':'固定真实起止面中心，在相邻三角面共有边内约束收紧折线路径，再在每个真实三角面内以重心坐标细分至最多8毫米间隔；不使用自由样条，不跨曲面或缺口平滑。',
        'descriptionZh':'涉及组织的范围参考段，采样点来自真实网格表面；沿表面的示意走向只用于看清位置及范围，不代表纤维方向、精确附着范围、整条筋膜链或实测受力路径。'}


def context_between_seeds(model,key,pid,side,start_fractions,end_fractions,rule):
    mesh=model.mesh(key)
    return surface_context(model,key,pid,side,pick(model,key,seed(mesh,*start_fractions)),
        pick(model,key,seed(mesh,*end_fractions)),rule)


def build_connections(model,low=None):
    if low is None:
        low=Model(model.path.with_name('body-low.glb'))
    connections=[]
    common='无箭头连线用于说明研究报道的结构关系，不表示实际力矢量、力值、疼痛来源或治疗靶点。'
    targets=[];paths=[]
    for side in SIDES:
        other='left' if side=='right' else 'right'; ids=IDS[side]; opposite=IDS[other]
        ld=model.mesh(ids['ld']); gm=model.mesh(opposite['gm'])
        ld_seed=seed(ld,.84 if side=='right' else .16,.20,.45)
        a=target(model,ids['ld'],f'ld-tlf-{side}-ld',ZH[side]+'背阔肌下内侧',
            '背阔肌下内侧腱膜邻区；本模型未把背阔肌腱膜另分成独立网格。',side,ld_seed,
            lambda p,m:p[1]<m['lo'][1]+.38*(m['hi'][1]-m['lo'][1]) and abs(p[0])<.075,
            '在背阔肌下38%且距正中线75毫米以内的真实面中，选择近下内侧参考位置。')
        b=target(model,ids['tlf'],f'ld-tlf-{side}-tlf-ipsi',ZH[side]+'胸腰筋膜后层',
            '源模型标注的胸腰筋膜后层，邻近同侧背阔肌下内侧参考区。',side,a['position'],None,
            '在同侧胸腰筋膜后层真实面中选择最接近背阔肌参考位置的面。')
        gm_seed=(.0365 if other=='left' else -.0365,.972,.017)
        d=target(model,opposite['gm'],f'ld-tlf-{side}-gm',ZH[other]+'臀大肌上内侧',
            '对侧臀大肌上内侧的邻接参考区，非整块肌肉的几何中心。',other,gm_seed,
            lambda p,m:p[1]>m['hi'][1]-.09 and abs(p[0])<.038 and p[2]<.025,
            '在对侧臀大肌上90毫米、距正中线38毫米以内的真实面中选择避开髂骨的上内侧面。')
        c=target(model,opposite['tlf'],f'ld-tlf-{side}-tlf-contra',ZH[other]+'胸腰筋膜后层下部',
            '源模型胸腰筋膜后层下部，邻近对侧臀大肌上内侧参考区。',other,d['position'],None,
            '在对侧胸腰筋膜后层真实面中选择最接近臀大肌上内侧参考位置的面。')
        own=[a,b,c,d];targets+=own;paths.append(route_bridge(path(f'ld-tlf-{side}',side,own),model,low))
    connections.append({'id':'latissimus-thoracolumbar-contralateral-gluteus','nameZh':'背阔肌—胸腰筋膜—对侧臀大肌',
        'descriptionZh':'通过胸腰筋膜后层联系的跨侧结构关系。'+common,
        'evidenceZh':'尸解牵拉研究报告胸腰筋膜后层的位移和跨侧传递；活体研究报告背阔肌张力改变对侧髋被动变量。证据支持局部力学耦合的可能，不能确定此模型每点的受力方向。',
        'color':0xff79d1bd,'structureIds':list(dict.fromkeys(k for t in targets for k in t['structureIds'])),
        'paths':paths,'targets':targets,'sourceRefs':[SOURCES['vleeming1995'],SOURCES['carvalhais2013']],
        'geometryCoverageZh':'背阔肌、双侧胸腰筋膜后层和对侧臀大肌均有真实网格；连接处的细纤维与个体附着范围未被逐层建模。',
        'unmappedStructures':['背阔肌腱膜的独立分区','连接处显微纤维'],'reviewStatus':'provisional'})
    targets=[];paths=[]
    for side in SIDES:
        ids=IDS[side]; heel=model.mesh(ids['heel']); at=model.mesh(ids['at']); pa=model.mesh(ids['pa'])
        heel_seed=seed(heel,.5,.48,.04)
        a=target(model,ids['at'],f'heel-{side}-at',ZH[side]+'跟腱远端',
            '跟腱远端在跟骨后方的附着邻区。',side,heel_seed,
            lambda p,m:p[1]<m['lo'][1]+.25*(m['hi'][1]-m['lo'][1]),
            '仅在跟腱远端25%的真实面中选择最接近跟骨后部的面。')
        b=target(model,ids['heel'],f'heel-{side}-posterior',ZH[side]+'跟骨后部骨膜邻区',
            '本点锚于跟骨后部骨表面，作为骨膜邻区参照；没有独立的跟骨骨膜网格。',side,a['position'],
            lambda p,m:p[2]<m['lo'][2]+.45*(m['hi'][2]-m['lo'][2]),
            '在跟骨后45%的真实骨面中选择最接近跟腱远端参考点的面。')
        d=target(model,ids['pa'],f'heel-{side}-pa',ZH[side]+'足底腱膜近端',
            '足底腱膜靠近跟骨的近端参考区；不代表全部纤维的精确起点。',side,seed(pa,.5,.50,.02),
            lambda p,m:p[2]<m['lo'][2]+.16*(m['hi'][2]-m['lo'][2]),
            '在真实足底腱膜靠后16%的面中选择近跟骨参考位置。',view='sole')
        c=target(model,ids['heel'],f'heel-{side}-plantar',ZH[side]+'跟骨足底侧骨膜邻区',
            '本点锚于跟骨足底侧真实骨表面，作为足底腱膜近端与骨膜邻区参照；没有独立骨膜网格。',side,d['position'],
            lambda p,m:p[1]<m['lo'][1]+.62*(m['hi'][1]-m['lo'][1]) and p[2]<m['lo'][2]+.60*(m['hi'][2]-m['lo'][2]),
            '在跟骨下62%及后60%的真实骨面中选择最接近足底腱膜近端的面。',view='sole')
        own=[a,b,c,d];targets+=own;paths.append(route_bridge(path(f'heel-{side}',side,own),model,low))
    connections.append({'id':'achilles-calcaneal-region-plantar-aponeurosis','nameZh':'跟腱—跟骨邻区—足底腱膜',
        'descriptionZh':'跟腱腱周膜、跟骨周围组织与足底腱膜的局部关系。'+common,
        'evidenceZh':'尸解和组织学研究报道经跟骨骨膜的腱周膜连接；尸体足步态模拟显示跟腱负荷与足底腱膜张力相关。不能据此把成人跟腱主体画成直接连续的一根腱膜。',
        'color':0xffd7bd7b,'structureIds':list(dict.fromkeys(k for t in targets for k in t['structureIds'])),
        'paths':paths,'targets':targets,'sourceRefs':[SOURCES['stecco2013'],SOURCES['erdemir2004']],
        'geometryCoverageZh':'跟腱、跟骨与足底腱膜具有真实网格。骨膜邻区只锚在骨表面作参照；骨膜及跟腱腱周膜没有独立网格。',
        'unmappedStructures':['跟骨骨膜','跟腱腱周膜'],'reviewStatus':'provisional'})
    targets=[];paths=[]
    for side in SIDES:
        ids=IDS[side];bf=model.mesh(ids['bf'])
        a=target(model,ids['bf'],f'hamstring-{side}-bf',ZH[side]+'股二头肌长头近端',
            '股二头肌长头近端腱的模型邻区；短头不纳入此连接。',side,seed(bf,.5,.99,.5),
            lambda p,m:p[1]>m['hi'][1]-.028,
            '仅在长头近端28毫米内的真实三角面中选取代表位置。')
        b=target(model,ids['hip'],f'hamstring-{side}-ischium',ZH[side]+'坐骨结节邻区',
            '真实髋骨的下部、后侧坐骨结节邻区参照。骶结节韧带当前未提供网格，本点不是韧带实体或韧带附着边界。',side,a['position'],
            lambda p,m:p[1]<m['lo'][1]+.055 and p[2]<m['lo'][2]+.60*(m['hi'][2]-m['lo'][2]),
            '限制在真实髋骨最下55毫米及后60%的面中，选择最接近长头近端的骨面；禁止使用全髋骨中心。',radius=.015)
        own=[a,b];targets+=own;paths.append(path(f'hamstring-{side}',side,own))
    connections.append({'id':'biceps-long-head-ischial-sacrotuberous-region','nameZh':'股二头肌长头—坐骨结节邻区',
        'descriptionZh':'用于理解股二头肌长头与骶结节韧带在近端的研究关系。当前仅展示长头和坐骨结节参考区，不描画缺失韧带。'+common,
        'evidenceZh':'原始尸解施力实验报道股二头肌腱牵拉影响骶结节韧带张力；后续超声、尸解与组织学描述长头近端及韧带分层关系。连接存在变异，研究不能给出统一治疗点。',
        'color':0xffb8a5de,'structureIds':list(dict.fromkeys(k for t in targets for k in t['structureIds'])),
        'paths':paths,'targets':targets,'sourceRefs':[SOURCES['wingerden1993'],SOURCES['miguelperez2024']],
        'geometryCoverageZh':'股二头肌长头与髋骨为真实网格。坐骨结节邻区在局部骨面上选点；骶结节韧带缺失，未构造其假网格或跨骨盆假连线。',
        'unmappedStructures':['骶结节韧带','长头近端与韧带的个体纤维连接'],'reviewStatus':'provisional'})
    add_context_paths(model,connections)
    connections.extend(build_additional_connections(model,common))
    regions={
        'latissimus-thoracolumbar-contralateral-gluteus':['背部','腰部','臀部'],
        'achilles-calcaneal-region-plantar-aponeurosis':['小腿后侧','踝后部','足底'],
        'biceps-long-head-ischial-sacrotuberous-region':['大腿后侧','坐骨邻区'],
        'gluteus-maximus-iliotibial-tract':['臀部','大腿外侧'],
        'tensor-fasciae-latae-iliotibial-tract':['髋外侧','大腿外侧'],
        'palmaris-longus-flexor-retinaculum':['前臂前侧','腕掌侧'],
        'transversus-abdominis-thoracolumbar-fascia':['腹侧壁','腰部']}
    for connection in connections:
        connection['coverageKind']='local_research_relation'
        connection['bodyRegionsZh']=regions[connection['id']]
        connection['preferredViewNormal']=([0,0,1] if connection['id'] in
            ('tensor-fasciae-latae-iliotibial-tract','palmaris-longus-flexor-retinaculum') else [0,0,-1])
    return connections


def add_context_paths(model,connections):
    byid={connection['id']:connection for connection in connections}
    for side in SIDES:
        ids=IDS[side];other='left' if side=='right' else 'right';opposite=IDS[other]
        ld=byid['latissimus-thoracolumbar-contralateral-gluteus']
        original={t['id']:t for t in ld['targets']}
        mesh=model.mesh(ids['ld'])
        ld['paths'].append(surface_context(model,ids['ld'],f'context-ld-{side}',side,
            pick(model,ids['ld'],seed(mesh,.15 if side=='right' else .85,.88,.25)),
            original[f'ld-tlf-{side}-ld'],
            '背阔肌上外侧到既有下内侧连接参考区的真实相邻三角面表面走向；仅表示涉及组织范围。'))
        ld['paths'].append(context_between_seeds(model,ids['tlf'],f'context-tlf-{side}',side,
            (.45,.94,.1),(.45,.06,.1),'胸腰筋膜后层上、下部真实面的表面范围参考，不表示纤维或张力方向。'))
        ld['paths'].append(context_between_seeds(model,opposite['gm'],f'context-gm-cross-{side}',other,
            (.82 if other=='right' else .18,.90,.12),(.35 if other=='right' else .65,.10,.12),
            '对侧臀大肌后表面的上部至下部范围参考；不延伸成完整后功能线。'))
        heel=byid['achilles-calcaneal-region-plantar-aponeurosis']; targets={t['id']:t for t in heel['targets']}
        calf=ids['calf']
        guide=CALF_GUIDES[calf]
        heel['paths'].append(surface_context(model,calf,f'context-calf-{side}',side,
            sample(model,calf,guide[0]),sample(model,calf,guide[-1]),'腓肠肌内侧头后表面近端至远端的组织范围参考；不表示力线方向。'))
        at=model.mesh(ids['at'])
        heel['paths'].append(surface_context(model,ids['at'],f'context-achilles-{side}',side,
            pick(model,ids['at'],seed(at,.5,.94,.15)),targets[f'heel-{side}-at'],
            '跟腱近端至既有远端连接区的真实表面范围参考；不表示单根腱纤维走向。'))
        pa=model.mesh(ids['pa'])
        heel['paths'].append(surface_context(model,ids['pa'],f'context-plantar-{side}',side,
            targets[f'heel-{side}-pa'],pick(model,ids['pa'],seed(pa,.5,.25,.92)),
            '既有足底腱膜近端参考区至远端前足邻区的真实表面范围参考；不改变跟骨桥接解释。'))
        heel['structureIds']=list(dict.fromkeys(heel['structureIds']+[calf]))
        ham=byid['biceps-long-head-ischial-sacrotuberous-region'];targets={t['id']:t for t in ham['targets']}
        bf=model.mesh(ids['bf'])
        ham['paths'].append(surface_context(model,ids['bf'],f'context-biceps-long-{side}',side,
            targets[f'hamstring-{side}-bf'],pick(model,ids['bf'],seed(bf,.5,.06,.10)),
            '股二头肌长头既有近端参考区至远端肌腱邻区的后表面范围参考；缺失骶结节韧带没有被补画。'))


def build_additional_connections(model,common):
    connections=[]
    definitions=[
        ('gluteus-maximus-iliotibial-tract','臀大肌—髂胫束',0xffed987e,
         '臀大肌向阔筋膜及髂胫束的解剖附着关系。',
         '尸解研究报告臀大肌向阔筋膜及髂胫束的大范围附着。此处仅呈现模型中的邻接参考区与组织范围，不提供个体力值。',
         ['stecco2013gluteus'],'臀大肌与髂胫束均为真实网格；各肌纤维向阔筋膜的附着分区没有逐层拆分。',['阔筋膜全部分层','臀大肌向筋膜的个体纤维附着范围']),
        ('tensor-fasciae-latae-iliotibial-tract','阔筋膜张肌—髂胫束',0xff8cb5ee,
         '阔筋膜张肌远端与髂胫束的附着关系。',
         '尸解与力学研究记述阔筋膜张肌插入髂胫束，以及髂胫束的深浅层。当前单一髂胫束网格未复现研究中的全部层次。',
         ['birnbaum2004'],'阔筋膜张肌和髂胫束均为真实网格；源模型未分出髂胫束各层及完整包绕关系。',['髂胫束深浅层分区']),
        ('palmaris-longus-flexor-retinaculum','掌长肌—腕屈肌支持带',0xffe5abdf,
         '掌长肌腱与腕屈肌支持带邻区的解剖关系。',
         '上肢尸解观察到掌长肌向屈肌支持带及鱼际筋膜的腱性扩展。掌腱膜另有真实网格供观察；模型邻近不等于远端纤维已被重建。',
         ['stecco2007palmaris'],'掌长肌、腕屈肌支持带和掌腱膜均有真实网格；既有连接折线仍表示掌长肌与支持带邻区，鱼际筋膜与远端扩展纤维未逐束建模。',['鱼际筋膜','掌长肌远端扩展纤维']),
        ('transversus-abdominis-thoracolumbar-fascia','腹横肌—胸腰筋膜中后层',0xffa8cc78,
         '腹横肌腱膜与胸腰筋膜中层、后层的分支关系。',
         '尸解研究观察胸腰筋膜中层外侧与腹横肌腱膜、肌束连续；牵拉实验报告向中层和后层的张力传递。两条局部虚线分支表示研究关系，不代表同一根纤维穿行所有层。',
         ['barker2004','barker2007anatomy'],'腹横肌、胸腰筋膜中层及后层均为真实网格；腹横肌腱膜与外侧缝未独立拆网，不能显示其显微分支。',['腹横肌腱膜独立分区','胸腰筋膜外侧缝的微细连接'])]
    for cid,name,color,description,evidence,refs,coverage,missing in definitions:
        targets=[];paths=[]
        for side in SIDES:
            ids=IDS[side];outer=.04 if side=='right' else .96
            if cid=='gluteus-maximus-iliotibial-tract':
                gm=model.mesh(ids['gm']);itb=model.mesh(ids['itb'])
                a=target(model,ids['gm'],f'gm-itb-{side}-gm',ZH[side]+'臀大肌外侧附着邻区',
                    '臀大肌外侧靠近髂胫束的表面邻区；不代表全部浅层纤维的附着边界。',side,seed(itb,.5,.73,.25),
                    lambda p,m:abs(p[0])>max(abs(m['lo'][0]),abs(m['hi'][0]))*.72 and p[1]>m['lo'][1]+.30*(m['hi'][1]-m['lo'][1]),
                    '在臀大肌外侧28%且高于下30%的真实面中，选择靠近髂胫束上段的面。')
                b=target(model,ids['itb'],f'gm-itb-{side}-itb',ZH[side]+'髂胫束近端后部',
                    '真实髂胫束上段邻近臀大肌的参考面，非个体附着边界。',side,a['position'],
                    lambda p,m:p[1]>m['lo'][1]+.55*(m['hi'][1]-m['lo'][1]),
                    '在髂胫束近端45%的真实面中选择最接近臀大肌外侧参考区的面。')
                own=[a,b];paths.append(path(f'gm-itb-{side}',side,own))
                paths.append(context_between_seeds(model,ids['gm'],f'context-gm-lateral-{side}',side,
                    (.8 if side=='right' else .2,.90,.10),(outer,.38,.18),'臀大肌后表面至外侧邻区的组织范围参考；不是固定纤维方向。'))
                paths.append(context_between_seeds(model,ids['itb'],f'context-itb-gm-{side}',side,
                    (outer,.94,.5),(outer,.04,.5),'髂胫束近端至远端的实际外侧表面范围参考；不表示张力矢量。'))
            elif cid=='tensor-fasciae-latae-iliotibial-tract':
                tfl=model.mesh(ids['tfl'])
                a=target(model,ids['tfl'],f'tfl-itb-{side}-tfl',ZH[side]+'阔筋膜张肌远端',
                    '阔筋膜张肌远端腱膜邻区。',side,seed(tfl,outer,.03,.50),
                    lambda p,m:p[1]<m['lo'][1]+.20*(m['hi'][1]-m['lo'][1]),
                    '在阔筋膜张肌远端20%的真实面中选择远端外侧参考位置。')
                b=target(model,ids['itb'],f'tfl-itb-{side}-itb',ZH[side]+'髂胫束前上部',
                    '髂胫束前上部邻近阔筋膜张肌的真实表面参考区。',side,a['position'],
                    lambda p,m:p[1]>m['lo'][1]+.58*(m['hi'][1]-m['lo'][1]),
                    '在髂胫束近端42%的真实面中选择最接近阔筋膜张肌远端的面。')
                own=[a,b];paths.append(path(f'tfl-itb-{side}',side,own))
                paths.append(surface_context(model,ids['tfl'],f'context-tfl-{side}',side,
                    pick(model,ids['tfl'],seed(tfl,outer,.94,.5)),a,'阔筋膜张肌近端至远端的实际表面范围参考。'))
                paths.append(context_between_seeds(model,ids['itb'],f'context-itb-tfl-{side}',side,
                    (outer,.94,.65),(outer,.04,.65),'髂胫束实际外侧表面的长段参考；并非完整外侧筋膜链。'))
            elif cid=='palmaris-longus-flexor-retinaculum':
                pl=model.mesh(ids['pl']);fr=model.mesh(ids['fr']);wanted=seed(fr,.5,.5,.90)
                a=target(model,ids['pl'],f'palmaris-{side}-tendon',ZH[side]+'掌长肌腕部肌腱',
                    '掌长肌腱在腕掌侧与支持带邻近的真实表面区；掌长肌存在常见个体变异。',side,wanted,
                    lambda p,m:fr['lo'][1]-.015<p[1]<fr['hi'][1]+.025,
                    '限制在腕屈肌支持带上下邻近范围内，选择掌长肌最靠近支持带掌侧的真实面。')
                b=target(model,ids['fr'],f'palmaris-{side}-retinaculum',ZH[side]+'腕屈肌支持带掌侧',
                    '真实腕屈肌支持带掌侧的邻接参考区，不作为腕管穿刺或手术定位。',side,a['position'],
                    lambda p,m:p[2]>m['lo'][2]+.45*(m['hi'][2]-m['lo'][2]),
                    '在腕屈肌支持带前55%的真实面中选择最接近掌长肌腱参考区的面。',radius=.008)
                own=[a,b];paths.append(path(f'palmaris-{side}',side,own))
                paths.append(surface_context(model,ids['pl'],f'context-palmaris-{side}',side,
                    pick(model,ids['pl'],seed(pl,.5,.94,.8)),a,'掌长肌前臂近端至腕部肌腱的实际表面范围参考；此辅助线未延伸到另有网格的掌腱膜，也未重建远端扩展纤维。'))
                paths.append(context_between_seeds(model,ids['fr'],f'context-retinaculum-{side}',side,
                    (.08,.5,.9),(.92,.5,.9),'腕屈肌支持带掌侧横向范围参考，不表示纤维牵拉方向。'))
            else:
                tra=model.mesh(ids['tra']);mid=model.mesh(ids['tlfm']);posterior=model.mesh(ids['tlf'])
                a=target(model,ids['tra'],f'tra-tlf-{side}-tra',ZH[side]+'腹横肌后外侧腱膜邻区',
                    '腹横肌后外侧靠近胸腰筋膜的表面邻区；源模型没有分开标出腱膜。',side,seed(mid,.5,.55,.9),
                    lambda p,m:p[2]<m['lo'][2]+.25*(m['hi'][2]-m['lo'][2]) and mid['lo'][1]<p[1]<mid['hi'][1],
                    '在腹横肌后25%及胸腰筋膜中层对应高度的真实面中选择邻近后外侧腱膜区域。')
                b=target(model,ids['tlfm'],f'tra-tlf-{side}-middle',ZH[side]+'胸腰筋膜中层外侧',
                    '胸腰筋膜中层外侧的真实面参考区；不代表腱膜纤维的附着范围。',side,a['position'],
                    lambda p,m:abs(p[0])>min(abs(m['lo'][0]),abs(m['hi'][0]))+.55*(max(abs(m['lo'][0]),abs(m['hi'][0]))-min(abs(m['lo'][0]),abs(m['hi'][0]))),
                    '在胸腰筋膜中层外侧45%的真实面中选择最靠近腹横肌后外侧参考区的面。')
                c=target(model,ids['tlf'],f'tra-tlf-{side}-posterior',ZH[side]+'胸腰筋膜后层外侧',
                    '胸腰筋膜后层外侧参考区；虚线分支用于区别中、后层研究关系。',side,a['position'],
                    lambda p,m:abs(p[0])>.55*max(abs(m['lo'][0]),abs(m['hi'][0])),
                    '在胸腰筋膜后层外侧45%的真实面中选择最靠近腹横肌后外侧参考区的面。')
                own=[a,b,c];paths.extend((path(f'tra-tlf-{side}-middle',side,[a,b]),path(f'tra-tlf-{side}-posterior',side,[a,c])))
                paths.append(context_between_seeds(model,ids['tra'],f'context-tra-{side}',side,
                    (.40 if side=='right' else .60,.58,.88),(.40 if side=='right' else .60,.58,.06),
                    '腹横肌前外侧至后外侧真实表面的横向范围参考；不是源模型未提供的肌纤维测量。'))
                for tissue in ('tlfm','tlf'):
                    paths.append(context_between_seeds(model,ids[tissue],f'context-tra-{tissue}-{side}',side,
                        (.5,.92,.5),(.5,.08,.5),'所涉及胸腰筋膜层的上下范围参考，来源为实际相邻三角面。'))
            targets+=own
        connections.append({'id':cid,'nameZh':name,'descriptionZh':description+common,'evidenceZh':evidence,
            'color':color,'structureIds':list(dict.fromkeys(key for p in paths for key in p.get('structureIds',[])))+
                list(dict.fromkeys(key for t in targets for key in t['structureIds'])),
            'paths':paths,'targets':targets,'sourceRefs':[SOURCES[key] for key in refs],
            'geometryCoverageZh':coverage,'unmappedStructures':missing,'reviewStatus':'provisional'})
        connections[-1]['structureIds']=list(dict.fromkeys(connections[-1]['structureIds']))
        if cid=='palmaris-longus-flexor-retinaculum':
            connections[-1]['structureIds']+=['ZA_547570908','ZA_675376731']
    return connections


def point_triangle_distance(point,a,b,c):
    ab=sub(b,a);ac=sub(c,a);ap=sub(point,a);aa=dot(ab,ab);bb=dot(ab,ac);cc=dot(ac,ac)
    den=aa*cc-bb*bb
    if den>1e-24:
        u=(dot(ap,ab)*cc-dot(ap,ac)*bb)/den;v=(dot(ap,ac)*aa-dot(ap,ab)*bb)/den
        if u>=0 and v>=0 and u+v<=1:return norm(sub(point,add(a,add(mul(ab,u),mul(ac,v)))))
    def segment(x,y):
        xy=sub(y,x);t=max(0,min(1,dot(sub(point,x),xy)/max(dot(xy,xy),1e-24)))
        return norm(sub(point,add(x,mul(xy,t))))
    return min(segment(a,b),segment(a,c),segment(b,c))


def validate(connections,standard,low,anatomy):
    rows=[];ids=set();path_ids=set();all_structure_ids={s['id'] for s in anatomy['structures']}
    for connection in connections:
        assert {p['side'] for p in connection['paths']}==set(SIDES)
        assert connection['coverageKind']=='local_research_relation' and connection['bodyRegionsZh']
        assert set(connection['structureIds'])<=all_structure_ids
        for t in connection['targets']:
            assert t['id'] not in ids;ids.add(t['id']);g=t['sourceGeometry'];m=standard.mesh(g['nodeName'])
            tri=m['faces'][g['triangleIndex']];assert list(tri)==g['vertexIndices'];assert abs(sum(g['barycentric'])-1)<1e-12
            reconstructed=tuple(sum(m['vertices'][i][j]*weight for i,weight in zip(tri,g['barycentric'])) for j in range(3))
            error=norm(sub(reconstructed,t['position']));assert error<1e-8
            assert abs(norm(t['normal'])-1)<1e-8
            assert all(math.isfinite(x) for x in t['position']+t['normal'])
            assert (t['position'][0]>0) == (t['side']=='left'), ('side mismatch',t['id'])
            lm=low.mesh(g['nodeName']);position=t['position']
            distance=min(point_triangle_distance(position,*(lm['vertices'][i] for i in face)) for face in lm['faces'])
            assert distance<.012,(t['id'],'low-quality surface displacement >12mm',distance)
            # A bone proxy is a surface region, never its whole-bone center.
            center=mul(add(m['lo'],m['hi']),.5)
            if g['nodeName'] in ('FJ3152','FJ3288'):assert norm(sub(position,center))>.065
            rows.append({'targetId':t['id'],'nodeName':g['nodeName'],'triangleIndex':g['triangleIndex'],
                'standardReconstructionErrorM':error,'distanceToLowSurfaceM':distance,'normalUnitError':abs(norm(t['normal'])-1),
                'selectionRuleZh':g['selectionRuleZh']})
        byid={t['id']:t for t in connection['targets']}
        for p in connection['paths']:
            assert p['id'] not in path_ids;path_ids.add(p['id'])
            assert p['kind'] in ('unoriented_connection_schematic','anatomical_context_schematic') and p['notAForceVector']
            assert p['direction'] is None and p['forceMagnitude'] is None
            bindings=p.get('referencePoints',p['points'])
            assert len(bindings)==len(p['normals'])==len(p['sourceGeometrySamples'])>=2
            if p['kind']=='unoriented_connection_schematic':
                assert len(bindings)==len(p['targetIds'])
                assert all(byid[tid]['position']==point for tid,point in zip(p['targetIds'],bindings))
                if 'referencePoints' in p:
                    assert p['points'][0]==bindings[0] and p['points'][-1]==bindings[-1]
                    assert all(math.isfinite(n) for point in p['points'] for n in point)
                    assert max(norm(sub(a,b)) for a,b in zip(p['points'],p['points'][1:]))<.012
            else:
                assert not p['targetIds'] and p['surfaceWalkTriangleCount']>=2
                assert max(norm(sub(a,b)) for a,b in zip(p['points'],p['points'][1:]))<=.008000001
                optimization=p['surfaceOptimization']
                assert optimization['fixedEndpoints'] and optimization['maximumOffSurfaceDisplacementM']==0
                assert optimization['afterEdgeStringLengthM']<=optimization['beforeEdgeMidpointLengthM']+1e-12
            for index,(position,normal,g) in enumerate(zip(bindings,p['normals'],p['sourceGeometrySamples'])):
                mesh=standard.mesh(g['nodeName']);tri=mesh['faces'][g['triangleIndex']]
                assert list(tri)==g['vertexIndices'] and g['modelSha256']==standard.sha256
                assert g['meshGeometrySha256']==mesh['sha256'] and abs(sum(g['barycentric'])-1)<1e-12
                reconstructed=tuple(sum(mesh['vertices'][i][axis]*weight for i,weight in zip(tri,g['barycentric'])) for axis in range(3))
                error=norm(sub(position,reconstructed));assert error<1e-8
                assert abs(norm(normal)-1)<1e-8 and all(math.isfinite(v) for v in position+normal)
                if p['kind']=='anatomical_context_schematic':
                    assert (position[0]>0)==(p['side']=='left'),('path side mismatch',p['id'],index)
                lm=low.mesh(g['nodeName']);distance=distance_to_mesh(position,lm)
                assert distance<.012,(p['id'],index,'low-quality context displacement >12mm',distance)
                rows.append({'pathId':p['id'],'kind':p['kind'],'sampleIndex':index,'nodeName':g['nodeName'],
                    'standardReconstructionErrorM':error,'distanceToLowSurfaceM':distance})
    return rows


def distance_to_mesh(position,mesh):
    if 'faceRadii' not in mesh:
        mesh['faceRadii']=[max(norm(sub(mesh['vertices'][i],center)) for i in face)
            for face,center in zip(mesh['faces'],mesh['centers'])]
    best=min(norm(sub(position,p)) for p in mesh['centers'])
    for face,center,radius in zip(mesh['faces'],mesh['centers'],mesh['faceRadii']):
        if norm(sub(position,center))-radius<=best:
            best=min(best,point_triangle_distance(position,*(mesh['vertices'][i] for i in face)))
    return best


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.parse_args()
    standard=Model(ASSETS/'models/body-standard.glb');low=Model(ASSETS/'models/body-low.glb')
    required={key for side in IDS.values() for key in side.values()}
    missing=required-standard.nodes.keys()
    if missing:raise RuntimeError('追加真实筋膜网格尚未进入标准GLB，请等待资产构建完成: '+','.join(sorted(missing)))
    anatomy_path=ASSETS/'anatomy.json';anatomy=json.loads(anatomy_path.read_text())
    connections=build_connections(standard,low);attach_evidence(connections)
    audit=validate(connections,standard,low,anatomy);evidence_counts=validate_evidence(connections)
    original_targets=[t for connection in connections[:3] for t in connection['targets']]
    preserved=geometry_identity(connections)
    assert preserved=={'first20TargetsSha256':'74c6f5815efde579b8da949352ddfd9814675fb2807327969069a122512ecbc3',
        'all38TargetsSha256':'d23178b5b1df53d59c6d14e6bdcbfdf71a6f7159f3c0f20f399c4aaa6679a6e2',
        'all48PathsSha256':'f78e1d986136e290b64fca8dd968f69b3b3056b529b9a588458a626e8c7d314f',
        'all48PathBindingsSha256':'d07e7de37212bb0586bb83f0ccaea94a6650eea29313444716f62f99787830ab'},'Registered local geometry changed'
    document={'schemaVersion':3,'modelId':anatomy['modelId'],'sex':'male',
        'displayPolicy':{'lineKind':'unoriented_connection_schematic','forceVectors':False,'forceMagnitudes':False,
            'targetMeaningZh':'连接参考区：真实模型局部表面上的教学参照，不是触发点、治疗点或个体病灶。',
            'contextLineMeaningZh':'组织范围辅助线（非力线）',
            'relationLineMeaningZh':'文献连接关系示意（非实测受力路径）',
            'professionalAnatomicalReviewedTargets':0},
        'consensusBasis':consensus_basis(),
        'geometryLicenseNoteZh':'参考区坐标来自BodyParts3D与Z-Anatomy的派生模型，沿用随包提供的模型署名与CC BY-SA 4.0许可；研究说明为自行概述，未复制文献图版或长段原文。',
        'terminologyZh':'单个筋膜与更广义的筋膜系统分别标识。腱、腱膜和韧带保留其解剖名称；关系示意不构成国际或国家筋膜链点位标准。',
        'terminologySources':[
            {'title':'FIPAT Terminologia Anatomica 2, 2019; IFAA adopted 2020','url':'https://cdn.dal.ca/content/dam/dalhousie/pdf/library/FIPAT/TA2/FIPAT-TA2-Front-Matter.pdf',
             'licenseNoteZh':'术语本身为公有领域；完整出版物为CC BY-ND 4.0。此数据未复制标准全文或完整表格。'},
            {'title':'Fascial nomenclature: Update on related consensus process, 2019','url':'https://pubmed.ncbi.nlm.nih.gov/31183880/'},
            {'title':'全国科学技术名词审定委员会：人体解剖学名词第二版（2014）','url':'https://www.cnterm.cn/jggk/sdfwyh/rtjpxmcsdwyh/','noteZh':'作为中文核名基准；当前译名未逐条完成专业审定。'}],
        'connections':connections}
    destination=ASSETS/'content/fascia.json';destination.write_text(json.dumps(document,ensure_ascii=False,indent=2)+'\n')
    report={'schemaVersion':1,'generator':{'path':str(Path(__file__).relative_to(ROOT)),'sha256':digest(Path(__file__))},'reproduceCommand':'python3 tools/content/build_fascia.py','purposeZh':'核验筋膜关系示意的真实网格表面来源与双档坐标一致性，不是医学审校。',
        'inputs':[{'path':str(m.path.relative_to(ROOT)),'sha256':m.sha256} for m in (standard,low)]+[{'path':str(anatomy_path.relative_to(ROOT)),'sha256':digest(anatomy_path)}],
        'outputs':[{'path':str(destination.relative_to(ROOT)),'sha256':digest(destination)}],
        'connections':len(connections),'instances':sum(len({p['side'] for p in c['paths']}) for c in connections),
        'relationPaths':sum(p['kind']=='unoriented_connection_schematic' for c in connections for p in c['paths']),
        'contextPaths':sum(p['kind']=='anatomical_context_schematic' for c in connections for p in c['paths']),
        'targets':sum(len(c['targets']) for c in connections),'professionalAnatomicalReviewedTargets':0,'clinicalTargets':0,
        'originalTargetIdsRetained':len(original_targets),'geometryIdentity':preserved,
        'routedPaths':[p['id'] for c in connections for p in c['paths'] if 'referencePoints' in p],
        'evidenceReferences':sum(evidence_counts.values()),'evidenceKinds':evidence_counts,
        'evidenceClassMeaningZh':'类别区分研究观察，不是自定义强弱评分；辅助线不挂接传力证据。',
        'pathKinds':{kind:sum(p['kind']==kind for c in connections for p in c['paths'])
            for kind in ('unoriented_connection_schematic','anatomical_context_schematic')},
        'contextSamples':sum(len(p['points']) for c in connections for p in c['paths'] if p['kind']=='anatomical_context_schematic'),
        'pathMetrics':[{'id':p['id'],'connectionId':c['id'],'kind':p['kind'],'side':p['side'],
            'points':len(p['points']),'lengthM':sum(norm(sub(a,b)) for a,b in zip(p['points'],p['points'][1:])),
            'maximumSampleGapM':max(norm(sub(a,b)) for a,b in zip(p['points'],p['points'][1:])),
            'connectedSurfaceTriangles':p.get('connectedSurfaceTriangles'),
            'startResolutionShiftM':p.get('startResolutionShiftM',0.),
            'surfaceOptimization':p.get('surfaceOptimization')}
            for c in connections for p in c['paths']],
        'maxReconstructionErrorM':max(r['standardReconstructionErrorM'] for r in audit),
        'maxDistanceToLowSurfaceM':max(r['distanceToLowSurfaceM'] for r in audit),
        'targetAudit':[r for r in audit if 'targetId' in r],
        'contextSampleAudit':[r for r in audit if r.get('kind')=='anatomical_context_schematic'],
        'limitsZh':['所有参考区仍待专业解剖定位审校。','连接线只表达文献关系，不代表真实纤维轨迹或力矢量。',
                    '骶结节韧带、跟骨骨膜与跟腱腱周膜没有独立网格，未假造。',
                    'Z-Anatomy与BodyParts3D的共同配准为教学参考，不能等同个体精确配准。']}
    out=ROOT/'manifests/fascia-content.json';out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('connections','instances','targets','professionalAnatomicalReviewedTargets','maxReconstructionErrorM','maxDistanceToLowSurfaceM')},ensure_ascii=False))


if __name__=='__main__':main()
