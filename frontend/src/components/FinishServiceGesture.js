import React,{useEffect,useRef,useState} from 'react';
import {ChevronRight,Check} from 'lucide-react';
import {Button} from './ui/button';

const THRESHOLD=0.8;
const HANDLE_AND_PADDING=52;
export function finishDragProgress(startX,currentX,trackWidth) {
  const travel=trackWidth-HANDLE_AND_PADDING;
  if(!Number.isFinite(startX)||!Number.isFinite(currentX)||!Number.isFinite(travel)||travel<=0)return 0;
  return Math.min(1,Math.max(0,(currentX-startX)/travel));
}
export function finishDragReached(startX,currentX,trackWidth) {
  return finishDragProgress(startX,currentX,trackWidth)>=THRESHOLD && currentX-startX>=42;
}

// The swipe only opens a review step. No booking is completed until a deliberate
// confirmation button invokes the existing, authenticated in_progress->completed API.
export function FinishServiceGesture({booking,disabled=false,onFinish}) {
  const [progress,setProgress]=useState(0),[review,setReview]=useState(false),[saving,setSaving]=useState(false),[error,setError]=useState('');
  const track=useRef(null),activeDrag=useRef(null),request=useRef(false),mounted=useRef(false),heading=useRef(null);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;activeDrag.current=null;}},[]);
  useEffect(()=>{if(review)heading.current?.focus();},[review]);
  useEffect(()=>{if(disabled){activeDrag.current=null;setProgress(0);}},[disabled]);
  const blocked=disabled||saving;
  const openReview=()=>{if(blocked||request.current||booking.status!=='in_progress')return;activeDrag.current=null;setProgress(0);setError('');setReview(true);};
  const begin=e=>{
    if(blocked||activeDrag.current||e.button>0||e.isPrimary===false)return;
    const width=track.current?.getBoundingClientRect().width||0;
    if(width<=HANDLE_AND_PADDING)return;
    activeDrag.current={pointerId:e.pointerId,startX:e.clientX,width};setProgress(0);setError('');
    try{e.currentTarget.setPointerCapture?.(e.pointerId);}catch{/* A canceled pointer never completes a gesture. */}
  };
  const move=e=>{
    const drag=activeDrag.current;if(!drag||drag.pointerId!==e.pointerId||blocked)return;
    setProgress(finishDragProgress(drag.startX,e.clientX,drag.width));
  };
  const cancelDrag=()=>{activeDrag.current=null;setProgress(0);};
  const end=e=>{
    const drag=activeDrag.current;if(!drag||drag.pointerId!==e.pointerId)return;
    const reached=!blocked&&finishDragReached(drag.startX,e.clientX,drag.width);
    cancelDrag();if(reached)openReview();
  };
  const dismiss=()=>{if(request.current)return;cancelDrag();setReview(false);setError('');};
  const submit=async()=>{
    if(!review||blocked||request.current||booking.status!=='in_progress')return;
    request.current=true;setSaving(true);setError('');
    let completed=false;
    try{completed=(await onFinish())===true;}catch{/* Unconfirmed completion is never optimistic. */}
    finally{request.current=false;if(mounted.current){setSaving(false);setReview(false);cancelDrag();if(!completed)setError('Completion was not confirmed. Check the refreshed booking status before trying again.');}}
  };
  if(booking.status!=='in_progress')return null;
  const reviewId=`finish-review-${booking.id}`;
  return <section className="mt-4 border-t border-slate-800 pt-4 space-y-3" aria-label="Finish service">
    {!review?<>
      <p className="text-sm text-slate-300" id={`finish-instruction-${booking.id}`}>When the work is done, swipe the handle to review completion, or use the button below.</p>
      <div ref={track} data-testid={`finish-track-${booking.id}`} aria-hidden="true" className={`relative overflow-hidden rounded-full h-14 border ${blocked?'opacity-50 border-slate-700 bg-slate-900':'border-violet-500 bg-slate-950'}`} style={{touchAction:'pan-y',userSelect:'none'}}>
        <div className="absolute inset-y-0 left-0 bg-violet-700/40" style={{width:`${progress*100}%`}}/>
        <div className="absolute inset-0 flex items-center justify-center text-xs sm:text-sm text-slate-300 pointer-events-none pl-10">Swipe to review finish</div>
        <div data-testid={`finish-swipe-${booking.id}`} onPointerDown={begin} onPointerMove={move} onPointerUp={end} onPointerCancel={cancelDrag} onLostPointerCapture={cancelDrag} className={`absolute top-1 bottom-1 w-11 rounded-full flex items-center justify-center text-white ${blocked?'bg-slate-700':'bg-violet-600 cursor-grab active:cursor-grabbing'}`} style={{left:`calc(4px + ${progress*100}% - ${progress*HANDLE_AND_PADDING}px)`,touchAction:'pan-y'}}><ChevronRight size={23}/></div>
      </div>
      <Button type="button" data-testid={`advance-${booking.id}`} className="btn-secondary w-full" disabled={blocked} aria-expanded={review} aria-controls={reviewId} aria-describedby={`finish-instruction-${booking.id}`} onClick={openReview}>Review finish service</Button>
    </>:<div id={reviewId} role="region" aria-label="Confirm service completion" className="rounded-xl bg-slate-950 border border-violet-800 p-4 space-y-3">
      <h4 ref={heading} tabIndex={-1} className="font-semibold text-white">Confirm service completion</h4>
      <p className="text-sm text-slate-300">Confirm the service work is finished. This sets the booking to Completed after the server accepts the update. It does not collect, record, or confirm payment.</p>
      <div className="flex flex-wrap gap-2"><Button data-testid={`finish-confirm-${booking.id}`} type="button" className="btn-primary flex-1" disabled={blocked} onClick={submit}><Check size={18} className="mr-2"/>{saving?'Finishing…':'Complete service'}</Button><Button data-testid={`finish-cancel-${booking.id}`} type="button" className="btn-secondary flex-1" disabled={saving} onClick={dismiss}>Cancel</Button></div>
    </div>}
    {error&&<p role="alert" data-testid={`finish-error-${booking.id}`} className="text-sm text-red-300">{error}</p>}
  </section>;
}
