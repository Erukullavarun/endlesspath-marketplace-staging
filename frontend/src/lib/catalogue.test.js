import { catalogueUrl, formatServicePrice, hasServiceRating } from './catalogue';
test('category URL encodes only the selected API category',()=>expect(catalogueUrl({category:'home & repair'})).toBe('/services?category=home+%26+repair'));
test('search URL trims and safely encodes user search',()=>expect(catalogueUrl({search:'  AC & pipe  '})).toBe('/services?q=AC+%26+pipe'));
test('empty search returns unfiltered catalogue',()=>expect(catalogueUrl({search:'   '})).toBe('/services'));
test('service price uses INR and refuses unknown values',()=>{expect(formatServicePrice(1299)).toBe('₹1,299');expect(formatServicePrice(null)).toBe('Price not listed');});
test('ratings require valid backend count and value, never invented',()=>{expect(hasServiceRating({rating:4.8,reviews_count:0})).toBe(false);expect(hasServiceRating({rating:4.8,reviews_count:3})).toBe(true);expect(hasServiceRating({rating:8,reviews_count:3})).toBe(false);});
