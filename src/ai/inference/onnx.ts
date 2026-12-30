import * as ort from 'onnxruntime-web/wasm';
import type {Detection,Hazard} from '../../types';

const SIDE=640;
const APP_BASE_URL=typeof window==='undefined'?'/':import.meta.env.BASE_URL;
const MODEL_URL=`${APP_BASE_URL}models/firewatch-yolo11s.onnx`;
const MODEL_SHA256='1ab25ae6a26e711542e5b5e9670611476719532bc00ef1bd1a1657c01f24c2b4';
// Keep inference deterministic and compatible with local/offline browser builds.
ort.env.wasm.numThreads=1;
ort.env.wasm.proxy=false;
// Firewatch v0.1.0 model metadata and reference postprocess use class 0=smoke, 1=fire.
let classNames:Hazard[]=['smoke','fire'];
let session:ort.InferenceSession|null=null;
let modelState:{state:'loading'|'ready'|'error';message:string}={state:'loading',message:'Loading built-in fire and smoke model...'};
const stateListeners=new Set<()=>void>();
function setState(state:'loading'|'ready'|'error',message:string){modelState={state,message};for(const listener of stateListeners)listener()}
export const subscribeModelState=(listener:()=>void)=>{stateListeners.add(listener);return()=>stateListeners.delete(listener)};
export const getModelStatus=()=>modelState;
export const isModelReady=()=>session!==null;

async function createSession(data:ArrayBuffer){
 const next=await ort.InferenceSession.create(data,{executionProviders:['wasm'],graphOptimizationLevel:'basic'});
 if(next.inputNames.length!==1||next.outputNames.length!==1)throw new Error('The bundled model has an unexpected input/output layout.');
 const input=next.inputMetadata[0],output=next.outputMetadata[0];
 if(!input?.isTensor||input.type!=='float32'||JSON.stringify(input.shape)!==JSON.stringify([1,3,SIDE,SIDE]))throw new Error('Unexpected model input metadata. Expected float32 [1,3,640,640].');
 if(!output?.isTensor||output.type!=='float32'||output.shape.length!==3||!output.shape.includes(6)||!output.shape.includes(8400))throw new Error('Unexpected model output metadata. Expected float32 YOLO output [1,6,8400].');
 return next;
}
export async function loadModelBytes(bytes:ArrayBuffer){
 setState('loading','Verifying the built-in model...');
 try{
  const digest=await crypto.subtle.digest('SHA-256',bytes);
  const checksum=[...new Uint8Array(digest)].map(x=>x.toString(16).padStart(2,'0')).join('');
  if(checksum!==MODEL_SHA256)throw new Error('Model checksum verification failed; refusing to load it.');
  setState('loading','Starting browser inference engine...');
  session=await createSession(bytes);classNames=['smoke','fire'];
  setState('ready','Firewatch YOLO11s - fire + smoke - running locally');
 }catch(error){session=null;setState('error',error instanceof Error?error.message:String(error));throw error}
}
async function loadBundledModel(){
 try{
  setState('loading','Downloading built-in fire and smoke model...');
  const response=await fetch(MODEL_URL);
  if(!response.ok)throw new Error(`Model download failed (${response.status}).`);
  setState('loading','Verifying and starting local model...');
  await loadModelBytes(await response.arrayBuffer());
 }catch(error){setState('error',error instanceof Error?error.message:String(error))}
}
let bundledLoad:Promise<void>|null=null;
function ensureBundledModel(){if(!bundledLoad)bundledLoad=loadBundledModel();return bundledLoad}
if(typeof window!=='undefined')void ensureBundledModel();

/** Optional expert model override. The shipped Firewatch model loads automatically. */
export async function loadModel(file:File,classes:Hazard[]){
 if(!classes.length)throw new Error('Select at least one output class.');
 setState('loading',`Loading ${file.name}...`);
 try{const next=await createSession(await file.arrayBuffer());session=next;classNames=classes;setState('ready',`${file.name} custom local model`);return session.inputNames[0]}
 catch(error){setState('error',error instanceof Error?error.message:String(error));throw error}
}

type FrameSize={width:number;height:number};
function sizeOf(source:CanvasImageSource):FrameSize{
 const s=source as CanvasImageSource&{videoWidth?:number;videoHeight?:number;naturalWidth?:number;naturalHeight?:number;width:number;height:number};
 const width=s.videoWidth||s.naturalWidth||s.width,height=s.videoHeight||s.naturalHeight||s.height;
 if(!width||!height)throw new Error('The selected frame is not ready for analysis.');
 return{width,height};
}
function letterbox(source:CanvasImageSource){
 const {width,height}=sizeOf(source),ratio=Math.min(SIDE/height,SIDE/width),scaledW=Math.round(width*ratio),scaledH=Math.round(height*ratio);
 const left=Math.round((SIDE-scaledW)/2-.1),top=Math.round((SIDE-scaledH)/2-.1);
 const canvas=document.createElement('canvas');canvas.width=SIDE;canvas.height=SIDE;
 const ctx=canvas.getContext('2d',{willReadFrequently:true});if(!ctx)throw new Error('Canvas is unavailable in this browser.');
 ctx.fillStyle='rgb(114,114,114)';ctx.fillRect(0,0,SIDE,SIDE);ctx.imageSmoothingEnabled=true;ctx.imageSmoothingQuality='low';ctx.drawImage(source,left,top,scaledW,scaledH);
 const pixels=ctx.getImageData(0,0,SIDE,SIDE).data,tensor=new Float32Array(3*SIDE*SIDE),plane=SIDE*SIDE;
 for(let i=0;i<plane;i++){tensor[i]=pixels[i*4]/255;tensor[plane+i]=pixels[i*4+1]/255;tensor[plane*2+i]=pixels[i*4+2]/255}
 return{tensor,width,height,ratio,left,top};
}
function iou(a:number[],b:number[]){const x1=Math.max(a[0],b[0]),y1=Math.max(a[1],b[1]),x2=Math.min(a[2],b[2]),y2=Math.min(a[3],b[3]);const intersection=Math.max(0,x2-x1)*Math.max(0,y2-y1),areaA=(a[2]-a[0])*(a[3]-a[1]),areaB=(b[2]-b[0])*(b[3]-b[1]);return intersection/(areaA+areaB-intersection+1e-9)}
function decode(data:Float32Array,dims:readonly number[],frame:{width:number;height:number;ratio:number;left:number;top:number}):Detection[]{
 const channelFirst=dims[1]<dims[2],channels=channelFirst?dims[1]:dims[2],rows=channelFirst?dims[2]:dims[1];
 if(channels!==4+classNames.length)throw new Error(`Expected ${4+classNames.length} YOLO output channels but received ${channels}.`);
 const at=(r:number,c:number)=>channelFirst?data[c*rows+r]:data[r*channels+c];
 const candidates:{box:number[];score:number;type:Hazard}[]=[];
 for(let r=0;r<rows;r++){
  let classId=0,score=0;
  for(let c=0;c<classNames.length;c++){const value=at(r,4+c);if(value>score){score=value;classId=c}}
  const type=classNames[classId],threshold=type==='fire'?.4:.5;
  if(score<threshold)continue;
  const cx=at(r,0),cy=at(r,1),w=at(r,2),h=at(r,3);
  let x1=(cx-w/2-frame.left)/frame.ratio,y1=(cy-h/2-frame.top)/frame.ratio,x2=(cx+w/2-frame.left)/frame.ratio,y2=(cy+h/2-frame.top)/frame.ratio;
  x1=Math.max(0,Math.min(frame.width,x1));y1=Math.max(0,Math.min(frame.height,y1));x2=Math.max(0,Math.min(frame.width,x2));y2=Math.max(0,Math.min(frame.height,y2));
  if(x2>x1&&y2>y1)candidates.push({box:[x1,y1,x2,y2],score,type});
 }
 candidates.sort((a,b)=>b.score-a.score);
 const kept:typeof candidates=[];
 for(const item of candidates){if(kept.filter(k=>k.type===item.type).every(k=>iou(k.box,item.box)<=.45))kept.push(item);if(kept.length===100)break}
 const timestamp=new Date().toISOString();
 return kept.map(({box:[x1,y1,x2,y2],score,type})=>({type,confidence:score,x:x1/frame.width,y:y1/frame.height,width:(x2-x1)/frame.width,height:(y2-y1)/frame.height,timestamp}));
}
export async function detect(source:CanvasImageSource):Promise<Detection[]>{
 if(!session)await ensureBundledModel();
 if(!session)throw new Error(`Fire and smoke model unavailable: ${modelState.message}`);
 const frame=letterbox(source),input=new ort.Tensor('float32',frame.tensor,[1,3,SIDE,SIDE]);
 const result=await session.run({[session.inputNames[0]]:input});
 const output=result[session.outputNames[0]];
 if(!(output.data instanceof Float32Array))throw new Error('The model returned a non-float32 tensor.');
 return decode(output.data,output.dims,frame);
}

