import type {Detection} from '../../types';

/** Keep the current model output only after it appears in at least two of the last three samples. */
export class TemporalConfirmer {
 private history:Detection[][]=[];
 reset(){this.history=[]}
 update(current:Detection[]):Detection[]{
  this.history=[...this.history,current].slice(-3);
  return current.filter(d=>{
   let hits=0;
   for(const frame of this.history){
    if(frame.some(other=>other.type===d.type&&this.overlap(d,other)>=.3))hits++;
   }
   return hits>=2;
  });
 }
 private overlap(a:Detection,b:Detection){
  const ax2=a.x+a.width,ay2=a.y+a.height,bx2=b.x+b.width,by2=b.y+b.height;
  const iw=Math.max(0,Math.min(ax2,bx2)-Math.max(a.x,b.x)),ih=Math.max(0,Math.min(ay2,by2)-Math.max(a.y,b.y));
  const intersection=iw*ih,union=a.width*a.height+b.width*b.height-intersection;
  return intersection/(union+1e-9);
 }
}
