// Counts come from the actual catalogue API, never static category templates.
export function categoryAvailability(category) {
  const n=category?.service_count;
  if (!Number.isSafeInteger(n) || n<0) return 'Availability not confirmed';
  if (!n) return 'No listings yet';
  return n===1?'1 listed service':`${n} listed services`;
}
export function categoryExamples(category) {
  return Array.isArray(category?.sub_services) ? category.sub_services.filter(v=>typeof v==='string'&&v.trim()) : [];
}
