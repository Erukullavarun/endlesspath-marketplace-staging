/** Presentation only. The server and native wrapper independently enforce access.
 * Normal web remains unchanged; this held WebView wrapper never uses legacy
 * approximate location routes, so hide those controls rather than request GPS
 * unnecessarily. The user-agent tag is NOT authentication or authorization.
 */
export const isConnectedGpsQa=()=>typeof navigator!=='undefined'&&/\bEndlessPathForegroundGPSQA\/1\b/.test(navigator.userAgent||'');
