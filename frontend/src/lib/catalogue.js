export const SEARCH_LIMIT = 120;
export const catalogueUrl = ({ search = '', category = '' } = {}) => {
  const params = new URLSearchParams();
  if (search.trim()) params.set('q', search.trim().slice(0, SEARCH_LIMIT));
  if (category) params.set('category', category);
  const query = params.toString();
  return `/services${query ? `?${query}` : ''}`;
};
export const formatServicePrice = price => typeof price === 'number' && Number.isFinite(price) && price >= 0
  ? new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2, minimumFractionDigits: 0 }).format(price)
  : 'Price not listed';
export const hasServiceRating = service => Number.isFinite(service.rating) && service.rating > 0 && service.rating <= 5 && Number.isInteger(service.reviews_count) && service.reviews_count > 0;
