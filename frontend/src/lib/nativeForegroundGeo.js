/** Optional adapter contract for a separately reviewed Capacitor mobile app.
 * Native app must inject real @capacitor/geolocation and @capacitor/app plugins.
 * No plugin imports, permissions, or native collection are enabled in the web candidate.
 */
export async function createNativeForegroundGeo({Geolocation,App}){
  let active=Boolean((await App.getState()).isActive), disposed=false;
  const backgroundCallbacks=new Set();
  const listener=await App.addListener('appStateChange',state=>{
    active=Boolean(state.isActive);
    if(!active)for(const stop of backgroundCallbacks)stop();
  });
  const visible=()=>active&&!disposed;
  const geo={getCurrentPosition(success,error,options){
    void (async()=>{
      try{
        if(!visible())throw Error('App is not in the foreground');
        // The foreground tracking controller calls this only after explicit booking consent.
        let permission=await Geolocation.checkPermissions();
        if(permission.location!=='granted')permission=await Geolocation.requestPermissions({permissions:['location']});
        if(!visible()||permission.location!=='granted')throw Error('Precise location permission not granted');
        const position=await Geolocation.getCurrentPosition({...options,enableHighAccuracy:true,maximumAge:0});
        if(!visible())throw Error('App is not in the foreground');
        success(position);
      }catch(e){error(e);}
    })();
  }};
  return {geo,visible,subscribeBackground(stop){backgroundCallbacks.add(stop);return()=>backgroundCallbacks.delete(stop);},async dispose(){disposed=true;active=false;for(const stop of backgroundCallbacks)stop();backgroundCallbacks.clear();await listener.remove();}};
}
