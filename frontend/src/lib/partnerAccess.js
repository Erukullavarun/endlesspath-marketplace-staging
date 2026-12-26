const activeStatuses = ['pending','accepted','on_the_way','in_progress'];
const nextStatuses = {pending:['accepted','rejected'],accepted:['on_the_way'],on_the_way:['in_progress'],in_progress:['completed']};
export const approvedPartner = user => user?.role==='provider' && user.provider_status==='approved' && typeof user.id==='string' && !!user.id;
export const ownsProviderBooking = (booking,user) => user?.role==='provider' && typeof user.id==='string' && !!user.id && booking?.provider_id===user.id;
export const providerMayWork = (booking,user) => approvedPartner(user) && ownsProviderBooking(booking,user) && booking.provider_work_allowed===true && booking.provider_access_restricted===false && activeStatuses.includes(booking.status);
export const providerMayTransition = (booking,user,next) => providerMayWork(booking,user) && (nextStatuses[booking.status]||[]).includes(next);
export const providerMayShare = booking => booking?.provider_work_allowed===true && booking.provider_access_restricted===false && ['on_the_way','in_progress'].includes(booking.status) && booking.location_sharing_blocked!==true;
export const partnerUnavailable = booking => booking?.assigned_provider_available===false && activeStatuses.includes(booking.status);
export function providerHistoryRow(booking,user,stale=false) {
  if(!stale&&providerMayWork(booking,user))return booking;
  // Do not render or search private details from a legacy/stale/malformed feed.
  return {...booking,customer_id:'',customer_name:'',service_address:null,notes:null,customer_job_pin:null,provider_live_location:null,provider_location:null,location_sharing_blocked:true,foreground_tracking_allowed:false,provider_work_allowed:false,timeline:(booking.timeline||[]).map(({status,at})=>({status,at}))};
}
