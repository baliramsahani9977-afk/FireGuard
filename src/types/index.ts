export type Hazard='fire'|'smoke'|'smoking';
export type Detection={type:Hazard;confidence:number;x:number;y:number;width:number;height:number;timestamp:string};
export type EventRecord={id:string;type:Hazard;timestamp:string;firstDetectedAt?:string;latestConfirmedAt?:string;confidence:number;source:string;acknowledged:boolean};
