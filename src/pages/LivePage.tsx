import {useEffect,useRef,useState,useSyncExternalStore} from 'react';
import {AlertTriangle,Camera,Pause,Play,RotateCw,ShieldCheck,Square,Volume2,VolumeX} from 'lucide-react';
import {Link} from 'react-router-dom';
import {addDetections,getEvents} from '../services/storageService';
import {detect,getModelStatus,isModelReady,subscribeModelState} from '../ai/inference/onnx';
import {detectCigarette} from '../ai/inference/cigarette';
import {getBackendStatus,isBackendUnavailableError,predictImage,subscribeBackendStatus} from '../ai/inference/backend';
import {TemporalConfirmer} from '../ai/postprocessing/temporal';
import type {Detection} from '../types';

type CameraState='inactive'|'starting'|'running';
type OverlayGeometry={left:number;top:number;width:number;height:number};
const CONFIRMATION_TEXT='Boxes are shown after a matching model detection appears in 2 of the last 3 processed frames.';

function useModel(){return useSyncExternalStore(subscribeModelState,getModelStatus,getModelStatus)}
function useBackend(){return useSyncExternalStore(subscribeBackendStatus,getBackendStatus,getBackendStatus)}

async function cameraFrame(video:HTMLVideoElement):Promise<Blob>{
 const canvas=document.createElement('canvas');canvas.width=video.videoWidth;canvas.height=video.videoHeight;
 const context=canvas.getContext('2d');if(!context)throw new Error('Camera frame could not be prepared for backend analysis.');
 context.drawImage(video,0,0,canvas.width,canvas.height);
 return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(new Error('Camera frame could not be encoded.')),'image/jpeg',0.88));
}

function cameraError(error:unknown){
 const e=error as DOMException;
 if(e?.name==='NotAllowedError'||e?.name==='SecurityError')return 'Camera permission was denied. Allow camera access for this site, then restart the camera.';
 if(e?.name==='NotFoundError'||e?.name==='DevicesNotFoundError')return 'No camera was found. Connect a camera and try again.';
 if(e?.name==='NotReadableError'||e?.name==='TrackStartError')return 'The camera is busy or unavailable. Close other apps using it, then restart the camera.';
 if(e?.name==='OverconstrainedError')return 'The camera could not meet the requested video settings.';
 return e?.message||'Unable to start the camera.';
}

export default function LivePage(){
 const model=useModel();
 const backend=useBackend();
 const cameraRef=useRef<HTMLDivElement>(null),videoRef=useRef<HTMLVideoElement>(null);
 const streamRef=useRef<MediaStream|null>(null),attemptRef=useRef(0),busyRef=useRef(false),cigaretteErrorLogged=useRef(false);
 const confirmer=useRef(new TemporalConfirmer()),sampleTimes=useRef<number[]>([]),startTime=useRef(0),lastInference=useRef(0);
 const [cameraState,setCameraState]=useState<CameraState>('inactive'),[paused,setPaused]=useState(false),[permission,setPermission]=useState('unknown');
 const [sampleInterval,setSampleInterval]=useState(250);
 const [error,setError]=useState(''),[aiMessage,setAiMessage]=useState('Waiting for model'),[detections,setDetections]=useState<Detection[]>([]);
 const [latency,setLatency]=useState(0),[fps,setFps]=useState(0),[dropped,setDropped]=useState<number|null>(null),[memoryMb,setMemoryMb]=useState<number|null>(null),[sampleCount,setSampleCount]=useState(0);
 const [geometry,setGeometry]=useState<OverlayGeometry>({left:0,top:0,width:100,height:100});
 const [muted,setMuted]=useState(localStorage.getItem('muted')==='true');

 const stopCamera=()=>{
  attemptRef.current++;
  const active=streamRef.current;streamRef.current=null;
  active?.getTracks().forEach(track=>{track.onended=null;track.stop()});
  if(videoRef.current)videoRef.current.srcObject=null;
  setCameraState('inactive');setPaused(false);setSampleCount(0);setFps(0);setLatency(0);setDropped(null);setDetections([]);setAiMessage('Camera stopped');
  sampleTimes.current=[];confirmer.current.reset();
 };

 useEffect(()=>{
  let alive=true;
  try{navigator.permissions?.query({name:'camera' as PermissionName}).then(result=>{if(alive){setPermission(result.state);result.onchange=()=>alive&&setPermission(result.state)}}).catch(()=>{})}catch{}
  return()=>{alive=false;attemptRef.current++;streamRef.current?.getTracks().forEach(track=>track.stop());streamRef.current=null};
 },[]);

 useEffect(()=>{
  if(cameraState!=='running')return;
  const video=videoRef.current,container=cameraRef.current;if(!video||!container)return;
  const update=()=>{
   const vw=video.videoWidth,vh=video.videoHeight,rect=container.getBoundingClientRect();if(!vw||!vh||!rect.width||!rect.height)return;
   const scale=Math.min(rect.width/vw,rect.height/vh),width=vw*scale,height=vh*scale;
   setGeometry({left:(rect.width-width)/2/rect.width*100,top:(rect.height-height)/2/rect.height*100,width:width/rect.width*100,height:height/rect.height*100});
  };
  video.addEventListener('loadedmetadata',update);const observer=new ResizeObserver(update);observer.observe(container);update();
  return()=>{video.removeEventListener('loadedmetadata',update);observer.disconnect()};
 },[cameraState]);

 useEffect(()=>{
  if(cameraState!=='running'||paused)return;
  const memoryApi=performance as Performance&{measureUserAgentSpecificMemory?:()=>Promise<{bytes:number}>};
  if(!memoryApi.measureUserAgentSpecificMemory){setMemoryMb(null);return}
  let alive=true;const measure=()=>void memoryApi.measureUserAgentSpecificMemory!().then(result=>{if(alive)setMemoryMb(Math.round(result.bytes/1048576))}).catch(()=>{if(alive)setMemoryMb(null)});measure();const memoryTimer=window.setInterval(measure,10000);
  return()=>{alive=false;clearInterval(memoryTimer)};
 },[cameraState,paused]);

 useEffect(()=>{
  if(cameraState!=='running'||paused)return;
  let cancelled=false,raf=0;
  const cancelFrame=()=>{if(raf)cancelAnimationFrame(raf);raf=0};
  const schedule=()=>{if(!cancelled&&!document.hidden&&!raf)raf=requestAnimationFrame(tick)};
  const visibility=()=>{
   if(document.hidden){cancelFrame();setAiMessage('Paused while this tab is hidden')}
   else schedule();
  };
  const tick=(now:number)=>{
   raf=0;if(cancelled)return;
   if(document.hidden){setAiMessage('Paused while this tab is hidden');return}
   const video=videoRef.current;
   if(backend.state!=='online'&&!isModelReady()){
    setAiMessage(backend.state==='offline'?'Backend offline; local ONNX model unavailable':backend.state==='model-error'?backend.message:'Waiting for backend or local model');schedule();return;
   }
   if(!video||video.readyState<HTMLMediaElement.HAVE_CURRENT_DATA||video.videoWidth===0||video.videoHeight===0){setAiMessage('Waiting for a decoded camera frame');schedule();return}
   if(busyRef.current||now-lastInference.current<sampleInterval){schedule();return}
   busyRef.current=true;lastInference.current=now;setAiMessage('Analyzing camera frames');
   const started=performance.now();
   const quality=(video as HTMLVideoElement&{getVideoPlaybackQuality?:()=>{droppedVideoFrames:number}}).getVideoPlaybackQuality?.();
   if(quality)setDropped(quality.droppedVideoFrames);
   void (async()=>{
    let result:Detection[];
    let source='Python backend';
    if(backend.state==='online'){
     try{result=await predictImage(await cameraFrame(video),'camera-frame.jpg')}
     catch(error){
      if(!isBackendUnavailableError(error)||!isModelReady())throw error;
      source='local ONNX fallback';result=await detect(video);
     }
    }else{source='local ONNX fallback';result=await detect(video)}
    const cigaretteResult=source==='Python backend'?[]:await detectCigarette(video).catch(error=>{if(!cigaretteErrorLogged.current){console.warn('Cigarette model unavailable:',error);cigaretteErrorLogged.current=true;}return [] as Detection[]});
     const confirmed=confirmer.current.update([...result,...cigaretteResult]),finished=performance.now();
    if(cancelled)return;
    setDetections(confirmed);setLatency(Math.round(finished-started));setSampleCount(n=>n+1);
    sampleTimes.current=[...sampleTimes.current.filter(t=>finished-t<10000),finished];
    const windowStart=Math.max(startTime.current,finished-10000);setFps(Math.round(sampleTimes.current.length/Math.max(.001,(finished-windowStart)/1000)*10)/10);
    addDetections(confirmed,'Camera');setAiMessage(`Inference active · ${source}`);
   })().catch(e=>{if(!cancelled){setError(`Inference failed: ${e instanceof Error?e.message:String(e)}`);setAiMessage('Inference error')}}).finally(()=>{
    busyRef.current=false;if(!cancelled)schedule();
   });
  };
  document.addEventListener('visibilitychange',visibility);startTime.current=performance.now();schedule();
  return()=>{cancelled=true;cancelFrame();document.removeEventListener('visibilitychange',visibility)};
 },[cameraState,paused,model.state,backend.state,sampleInterval]);

 const startCamera=async()=>{
  const attempt=++attemptRef.current;setError('');setCameraState('starting');setPaused(false);setAiMessage(backend.state==='online'?'Waiting for a decoded camera frame':model.state==='ready'?'Waiting for backend or local inference':'Waiting for backend or local model');
  streamRef.current?.getTracks().forEach(track=>track.stop());streamRef.current=null;
  setDetections([]);setSampleCount(0);setFps(0);setLatency(0);sampleTimes.current=[];confirmer.current.reset();
  if(!navigator.mediaDevices?.getUserMedia){setCameraState('inactive');setError('Camera access requires HTTPS or localhost in a supported browser.');return}
  try{
   const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{width:{ideal:1280},height:{ideal:720},frameRate:{ideal:30,max:30}}});
   if(attempt!==attemptRef.current){stream.getTracks().forEach(track=>track.stop());return}
   streamRef.current=stream;const video=videoRef.current;if(!video)throw new Error('Camera preview is unavailable.');
   video.srcObject=stream;await video.play();
   if(video.readyState<HTMLMediaElement.HAVE_CURRENT_DATA)await new Promise<void>((resolve,reject)=>{
    const timeout=window.setTimeout(()=>{cleanup();reject(new Error('Camera started but no video frame arrived.'))},10000);
    const loaded=()=>{cleanup();resolve()};const cleanup=()=>{clearTimeout(timeout);video.removeEventListener('loadeddata',loaded)};
    video.addEventListener('loadeddata',loaded,{once:true});
   });
   if(attempt!==attemptRef.current){stream.getTracks().forEach(track=>track.stop());return}
   stream.getVideoTracks().forEach(track=>track.onended=()=>{if(attempt===attemptRef.current){setCameraState('inactive');setAiMessage('Camera stream ended');setError('The camera stream ended. Restart the camera to continue.')}});
   setPermission('granted');setCameraState('running');setAiMessage(backend.state==='online'?'Python backend inference starting':'Local ONNX fallback ready');startTime.current=performance.now();
  }catch(e){if(attempt===attemptRef.current){streamRef.current?.getTracks().forEach(track=>track.stop());streamRef.current=null;setCameraState('inactive');setError(cameraError(e));setAiMessage('Camera unavailable')}}
 };

 const modelLabel=model.state==='ready'?'READY':model.state==='loading'?'LOADING':'UNAVAILABLE';
 const backendLabel=backend.state==='online'?'ONLINE':backend.state==='checking'?'CHECKING':backend.state==='model-error'?'MODEL ERROR':'OFFLINE';
 const cameraLabel=cameraState==='running'?(paused?'PAUSED':'RUNNING'):cameraState==='starting'?'STARTING':'STOPPED';
 useEffect(()=>{if(paused)setAiMessage('Analysis paused');else if(cameraState==='running')setAiMessage(backend.state==='online'?'Python backend inference starting':model.state==='ready'?'Local ONNX fallback ready':'Waiting for backend or local model')},[paused,cameraState,model.state,backend.state]);

 const eventCount=getEvents().filter(e=>e.source==='Camera').length;
 return <>
  <div className="title"><div><div className="eyebrow">MONITORING / CAMERA</div><h1>Live monitoring</h1><p>{CONFIRMATION_TEXT} A quiet frame does not prove a scene is safe.</p></div><div className="headright"><span className="pill"><i/>CAMERA {cameraLabel}</span><span className={'pill '+(backend.state==='online'?'green':backend.state==='offline'||backend.state==='model-error'?'amber':'neutral')}><i/>BACKEND {backendLabel}</span><span className={'pill '+(model.state==='ready'?'green':model.state==='error'?'amber':'neutral')}><i/>LOCAL MODEL {modelLabel}</span></div></div>
  <div className="panel">
   <div ref={cameraRef} className="camera"><video ref={videoRef} muted playsInline/><div className="camstatus"><i className={cameraState==='running'&&!paused?'live':''}/>{cameraState==='running'?(paused?'PAUSED':'LIVE CAMERA'):cameraState==='starting'?'STARTING CAMERA':'CAMERA INACTIVE'}</div>
    {cameraState==='running'&&<div className="cameraoverlay" style={{left:`${geometry.left}%`,top:`${geometry.top}%`,width:`${geometry.width}%`,height:`${geometry.height}%`}}>{detections.map((d,i)=><div key={`${d.type}-${i}`} className={'box '+d.type} style={{left:`${d.x*100}%`,top:`${d.y*100}%`,width:`${d.width*100}%`,height:`${d.height*100}%`}}><span>{d.type.toUpperCase()} · {(d.confidence*100).toFixed(0)}%</span></div>)}</div>}
    {cameraState!=='running'&&<div className="camempty"><Camera size={34}/><span>Camera preview appears here</span></div>}
    {cameraState==='running'&&!paused&&sampleCount>=2&&detections.length===0&&<div className="nohit">No confirmed model boxes in recent frames. A hazard may still be missed.</div>}
   </div>
   <div className="panelhead perf"><span>Camera: {cameraLabel} · Permission: {permission}</span><span>AI: {aiMessage}</span></div>
   <div className="panelhead perf"><span>Inference latency: {latency?`${latency} ms`:'—'}</span><span>Processed FPS: {fps||'—'} · Frames analyzed: {sampleCount}</span><span>Browser dropped frames: {dropped===null?'—':dropped}</span><span>Browser memory: {memoryMb===null?'not exposed':`${memoryMb} MB`}</span></div>
   {backend.state==='offline'&&<div className="note">Python backend is offline: {backend.message} {model.state==='ready'?(cameraState==='running'?'Local ONNX camera inference is active.':'Local ONNX inference is ready and will be used when the camera starts.'):'Local ONNX inference is not ready yet.'}</div>}
   {!window.isSecureContext&&<div className="note">This page is using an insecure HTTP address. Open FireGuard through HTTPS or http://localhost so the browser can grant camera access. HTTP LAN addresses cannot use the camera.</div>}
   {permission==='denied'&&<div className="note">Camera access is blocked by your browser. Open this site’s browser permissions, set Camera to Allow, then reload FireGuard and press Start camera.</div>}
   {backend.state==='model-error'&&<div className="error"><AlertTriangle size={16}/> Backend status: {backend.message}</div>}
   {model.state==='error'&&backend.state!=='online'&&<div className="error"><AlertTriangle size={16}/> Local ONNX fallback unavailable: {model.message}</div>}
   <label className="settingrow inferencecontrol">Minimum interval between model samples<select value={sampleInterval} onChange={e=>setSampleInterval(Number(e.target.value))}><option value={250}>250 ms</option><option value={500}>500 ms</option><option value={1000}>1,000 ms</option></select></label>
   <div className="actions">
    {cameraState==='running'?<button className="btn secondary" onClick={stopCamera}><Square size={15}/>Stop camera</button>:<button className="btn primary" disabled={cameraState==='starting'} onClick={()=>void startCamera()}><Play size={15}/>Start camera</button>}
    {cameraState==='running'&&<><button className="btn secondary" onClick={()=>setPaused(v=>!v)}>{paused?<Play size={15}/>:<Pause size={15}/>} {paused?'Resume analysis':'Pause analysis'}</button><button className="btn secondary" onClick={()=>void startCamera()}><RotateCw size={15}/>Restart camera</button></>}
    <button className="btn secondary" onClick={()=>{const next=!muted;setMuted(next);localStorage.setItem('muted',String(next))}}>{muted?<VolumeX size={15}/>:<Volume2 size={15}/>} Alerts {muted?'muted':'on'}</button>
    <Link className="btn secondary" to="/history"><ShieldCheck size={15}/>Event history ({eventCount})</Link>
   </div>
   {error&&<div className="error"><AlertTriangle size={16}/>{error}</div>}
  </div>
  <div className="footnote"><ShieldCheck size={15}/> Educational prototype only; it can miss hazards or raise false alerts. Keep certified fire alarms active.</div>
 </>;
}

