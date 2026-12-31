import type {Detection,Hazard} from '../../types';

export type BackendStatus={state:'checking'|'online'|'offline'|'model-error';message:string};

const configuredUrl=import.meta.env.VITE_FIREGUARD_API_URL?.trim()||(import.meta.env.DEV?'http://127.0.0.1:8000':'');
export const FIREGUARD_API_URL=configuredUrl.replace(/\/+$/,'');

let backendStatus:BackendStatus={state:'checking',message:'Checking Python detection backend'};
const listeners=new Set<()=>void>();
let healthTimer:number|undefined;

function publish(status:BackendStatus){
 backendStatus=status;
 for(const listener of listeners)listener();
}

export function subscribeBackendStatus(listener:()=>void){
 listeners.add(listener);
 return()=>listeners.delete(listener);
}

export function getBackendStatus(){return backendStatus}

export class BackendUnavailableError extends Error{
 constructor(message='Python detection backend is offline'){super(message);this.name='BackendUnavailableError'}
}

export function isBackendUnavailableError(error:unknown):error is BackendUnavailableError{
 return error instanceof BackendUnavailableError;
}

async function fetchWithTimeout(url:string,init:RequestInit={},timeoutMs=5000){
 if(!FIREGUARD_API_URL)throw new BackendUnavailableError('VITE_FIREGUARD_API_URL is not configured for this production deployment.');
 const controller=new AbortController();
 const timeout=window.setTimeout(()=>controller.abort(),timeoutMs);
 try{return await fetch(url,{...init,signal:controller.signal})}
 catch(error){
  if(error instanceof Error&&(error.name==='AbortError'||error instanceof TypeError))throw new BackendUnavailableError(`Cannot reach Python backend at ${FIREGUARD_API_URL}. Start fireguard_api.py and check its CORS settings.`);
  throw error;
 }finally{window.clearTimeout(timeout)}
}

export async function checkBackend(){
 try{
  const response=await fetchWithTimeout(`${FIREGUARD_API_URL}/health`,{},4000);
  if(!response.ok)throw new Error(`Backend health check returned HTTP ${response.status}.`);
  const health=await response.json() as {status?:unknown;model_loaded?:unknown};
  if(health.status!=='online'||health.model_loaded!==true){
   publish({state:'model-error',message:'Python backend is online, but its model is not ready'});
   return;
  }
  publish({state:'online',message:'Python detection backend ready'});
 }catch(error){
  if(isBackendUnavailableError(error))publish({state:'offline',message:error.message});
  else publish({state:'model-error',message:error instanceof Error?error.message:'Backend health check failed'});
 }
}

export function startBackendHealthChecks(){
 if(typeof window==='undefined'||healthTimer!==undefined)return;
 void checkBackend();
 healthTimer=window.setInterval(()=>void checkBackend(),10000);
}

function hazardFromLabel(label:unknown):Hazard|null{
 if(typeof label==='number')return label===0?'smoke':label===1?'fire':null;
 if(typeof label!=='string')return null;
 const normalized=label.trim().toLowerCase();
 if(normalized==='fire'||normalized==='flame')return'fire';
 if(normalized==='smoke')return'smoke';
 return null;
}

type PredictResponse={
 success?:boolean;
 error?:string;
 detections?:Array<{class?:unknown;confidence?:unknown;box?:unknown}>;
 image_width?:unknown;
 image_height?:unknown;
};

export async function predictImage(file:Blob,filename='image.jpg'):Promise<Detection[]>{
 const form=new FormData();
 form.append('file',file,filename);
 let response:Response;
 try{response=await fetchWithTimeout(`${FIREGUARD_API_URL}/predict`,{method:'POST',body:form},20000)}
 catch(error){
  if(isBackendUnavailableError(error))publish({state:'offline',message:error.message});
  throw error;
 }
 if(!response.ok)throw new Error(`Prediction request failed (HTTP ${response.status}).`);
 let payload:PredictResponse;
 try{payload=await response.json() as PredictResponse}
 catch{throw new Error('Prediction backend returned invalid JSON.')}
 if(payload.success===false||payload.error)throw new Error(payload.error||'Prediction backend could not analyze this image.');
 if(!Array.isArray(payload.detections))throw new Error('Prediction backend response is missing its detections list.');
 const imageWidth=Number(payload.image_width),imageHeight=Number(payload.image_height);
 if(!payload.detections.length)return[];
 if(!Number.isFinite(imageWidth)||imageWidth<=0||!Number.isFinite(imageHeight)||imageHeight<=0)throw new Error('Prediction backend returned invalid image dimensions.');
 const timestamp=new Date().toISOString();
 return payload.detections.flatMap((item):Detection[]=>{
  const type=hazardFromLabel(item.class),confidence=Number(item.confidence),box=item.box;
  if(!type||!Number.isFinite(confidence)||!Array.isArray(box)||box.length!==4)return[];
  const [rawX1,rawY1,rawX2,rawY2]=box.map(Number);
  if(![rawX1,rawY1,rawX2,rawY2].every(Number.isFinite)||rawX2<=rawX1||rawY2<=rawY1)return[];
  const x1=Math.max(0,Math.min(1,rawX1/imageWidth)),y1=Math.max(0,Math.min(1,rawY1/imageHeight));
  const x2=Math.max(0,Math.min(1,rawX2/imageWidth)),y2=Math.max(0,Math.min(1,rawY2/imageHeight));
  if(x2<=x1||y2<=y1)return[];
  return[{type,confidence:Math.max(0,Math.min(1,confidence)),x:x1,y:y1,width:x2-x1,height:y2-y1,timestamp}];
 });
}

startBackendHealthChecks();
