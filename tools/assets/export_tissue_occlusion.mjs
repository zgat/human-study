// Per-structure, two-sided visibility proxies for the exposed anatomy overlay.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {MeshoptSimplifier} from './vendor/meshopt_simplifier.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const inputPath = 'app/src/main/assets/models/body-low.glb';
const outputPath = 'app/src/main/assets/models/tissue-occlusion.bin';
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const source = fs.readFileSync(path.join(root,inputPath));
const size = source.readUInt32LE(12);
const doc = JSON.parse(source.toString('utf8',20,20+size));
function field(index) {
  const a=doc.accessors[index], view=doc.bufferViews[a.bufferView];
  const start=source.byteOffset+28+size+(view.byteOffset||0)+(a.byteOffset||0);
  if(view.byteStride) throw Error('Expected packed attribute');
  if(a.componentType===5126) return new Float32Array(source.buffer,start,a.count*3);
  if(a.componentType===5123) return Uint32Array.from(new Uint16Array(source.buffer,start,a.count));
  if(a.componentType===5125) return new Uint32Array(source.buffer,start,a.count);
  throw Error('Unsupported attribute');
}
await MeshoptSimplifier.ready;
const blocks=[], maxErrorM=.0025;
let total=0;
for(const node of doc.nodes) {
  if(node.name==='FJ2810') continue; // Intact skin uses its own higher-resolution surface.
  const primitive=doc.meshes[node.mesh].primitives[0];
  const p=field(primitive.attributes.POSITION), indices=field(primitive.indices);
  const [faces]=MeshoptSimplifier.simplify(indices,p,3,Math.min(indices.length,180*3),maxErrorM,['ErrorAbsolute']);
  if(!faces.length || faces.length%3) throw Error(node.name);
  const name=Buffer.from(node.name,'ascii');
  const header=Buffer.alloc(6+name.length);
  header.writeUInt16BE(name.length); name.copy(header,2); header.writeUInt32BE(faces.length/3,2+name.length);
  // Signed fixed point in 1/16 mm, sufficient for the full model +/-2.048 m.
  const triangles=Buffer.alloc(faces.length*6);
  for(let i=0;i<faces.length;i++) for(let j=0;j<3;j++) {
    const v=p[faces[i]*3+j];
    if(!Number.isFinite(v)) throw Error(node.name);
    triangles.writeInt16LE(Math.round(v*16000),(i*3+j)*2);
  }
  blocks.push(header,triangles); total+=faces.length/3;
}
if(total>500000) throw Error('Depth budget exceeded');
const header=Buffer.alloc(8); header.write('MTO1'); header.writeUInt32BE(blocks.length/2,4);
const output=Buffer.concat([header,...blocks]);
fs.writeFileSync(path.join(root,outputPath),output);
const report={input:{path:inputPath,sha256:hash(source)},generatorSha256:hash(fs.readFileSync(fileURLToPath(import.meta.url))),
  maxErrorM,output:{path:outputPath,sha256:hash(output),bytes:output.length,triangles:total,structures:blocks.length/2}};
fs.writeFileSync(path.join(root,'manifests/model-tissue-occlusion.json'),JSON.stringify(report,null,2)+'\n');
console.log(report.output);
