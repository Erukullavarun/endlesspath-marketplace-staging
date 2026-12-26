export const LIVE_STATES=['on_the_way','in_progress'];
export const PIN_STATES=['pending','accepted',...LIVE_STATES];
export const MAX_ACCURACY=5000;
export const SAMPLE_INTERVAL=12000;
export const POINT_FRESHNESS=45000;
export const positionPayload=(position,now=Date.now())=>{
  const {latitude,longitude,accuracy}=position?.coords||{};
  if (![latitude,longitude,accuracy].every(Number.isFinite)||Math.abs(latitude)>90||Math.abs(longitude)>180||accuracy<0||accuracy>MAX_ACCURACY) throw new Error('Device location is unavailable or too broad');
  if (Number.isFinite(position.timestamp)&&(position.timestamp<now-15000||position.timestamp>now+5000)) throw new Error('Device location is stale');
  return {latitude,longitude,accuracy_m:accuracy,consent:true};
};
export const visibleForeground=()=>typeof document!=='undefined'&&document.visibilityState!=='hidden';
export function distanceKm(a,b){
  if(!a||!b||![a.latitude,a.longitude,b.latitude,b.longitude].every(Number.isFinite))return null;
  const rad=Math.PI/180, dLat=(b.latitude-a.latitude)*rad,dLon=(b.longitude-a.longitude)*rad;
  const x=Math.sin(dLat/2)**2+Math.cos(a.latitude*rad)*Math.cos(b.latitude*rad)*Math.sin(dLon/2)**2;
  return 6371*2*Math.asin(Math.sqrt(Math.min(1,Math.max(0,x))));
}
export const pointIsFresh=(point,now=Date.now())=>{
  const updated=Date.parse(point?.updated_at||'');return Number.isFinite(updated)&&now-updated<POINT_FRESHNESS&&now-updated>=-5000;
};

/** Own only foreground polling, never background service or cached history. Inject geolocation/API in QA. */
export function createForegroundTracker({geo, api, visible=visibleForeground, onState=()=>{}, now=Date.now, setTimer=setTimeout, clearTimer=clearTimeout}){
  let generation=0, timer=null, expiryTimer=null, session=null, expiry=0, running=false;
  const cancelTimer=()=>{if(timer!==null){clearTimer(timer);timer=null;}};
  const current=g=>g===generation&&running&&visible()&&now()<expiry;
  async function stop(reason='Stopped sharing',report=true){
    const stopGeneration=++generation;running=false;cancelTimer();if(expiryTimer!==null){clearTimer(expiryTimer);expiryTimer=null;}const previous=session;session=null;expiry=0;
    if(report)onState({active:false,message:reason});
    if(previous){try{await api.stop(previous);}catch{if(report&&generation===stopGeneration)onState({active:false,message:'Stopped locally. The last point expires shortly if the server could not be reached.'});}}
  }
  function schedule(g){if(!current(g)){void stop('Tracking ended');return;}timer=setTimer(()=>poll(g),SAMPLE_INTERVAL);}
  function poll(g){
    timer=null;if(!current(g)){void stop('Tracking ended');return;}
    const id=session;
    try{geo.getCurrentPosition(async position=>{
      if(!current(g)||session!==id)return;
      let payload;
      try{payload=positionPayload(position,now());}catch{void stop('Device GPS is unavailable or too broad. Please restart when a fresh location is available.');return;}
      try{await api.point(id,payload);if(current(g)){onState({active:true,message:'Sharing a fresh GPS point with this customer while this screen is open.'});schedule(g);}}
      catch(error){if(!current(g))return;if(error?.response?.status===429){schedule(g);}else void stop('Location sharing stopped because the connection or booking changed.');}
    },()=>{if(current(g))void stop('Location permission or GPS unavailable. Sharing stopped.');},{enableHighAccuracy:true,timeout:10000,maximumAge:0});}
    catch{void stop('Location unavailable. Sharing stopped.');}
  }
  async function start(consent){
    if(consent!==true||!visible()||!geo?.getCurrentPosition||running)return false;
    const g=++generation;running=true;onState({active:true,message:'Requesting location permission…'});
    let result;
    try{result=await api.start();}catch{if(g===generation)await stop('Unable to start location sharing');return false;}
    const id=result?.session_id;const until=Date.parse(result?.expires_at||'');
    if(g!==generation||!running||!visible()||!id||!Number.isFinite(until)||until<=now()){
      if(id)try{await api.stop(id);}catch{}
      if(g===generation)await stop('Location sharing not started');return false;
    }
    session=id;expiry=until;expiryTimer=setTimer(()=>{if(g===generation)void stop('Live GPS session expired.');},Math.max(0,until-now()));poll(g);return true;
  }
  return {start,stop,isRunning:()=>running};
}
