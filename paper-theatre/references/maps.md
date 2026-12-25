# Maps at the right scale

Decide which geographic fact the viewer needs. A regional overview locates a place. A close view may need a waterway, terrain or streets absent from the overview. Source the geometry for that scale and period. Keep attribution and the date of the data. Use a distinct treatment for uncertain routes, historical reconstructions and modern reference features.

## Choose a base

- For an overview, make `film.json` → `map.box` wider than every planned view and run `python3 -I tools/geodata.py`. It writes simplified Natural Earth geometry to `film/geodata.js`. In a scene, `mapView(tex,{lon,lat,zoom,border:false})` omits the modern reference border. The renderer reports missing data or a card extending beyond the source window.
- At local scale, export verified, clipped GeoJSON in longitude and latitude degrees. A project module in `film/` can export those objects as ordinary JavaScript constants. Pass them to `geoLayer` once in `createScene`. A layer accepts a LineString, MultiLineString, Polygon with optional holes, MultiPolygon, Feature or FeatureCollection. Give different themes separate styles. Use `view.pt` for point features and text.
- Add `layers` to an overview, or use `base: 'local'` to draw a standalone vector map on paper. `zoom` is pixels per degree of latitude. `minZoom` is inclusive and `maxZoom` exclusive. For a moving local view, fix `lat0` near the middle latitude. This rectangular projection suits regional views away from the poles and date line.

```js
import { geoLayer, mapView, lineOn } from '../geo.js';
import { pin } from '../kit.js';
import { lakes, channels, course, port } from '../local-data.js';

// Inside createScene, with 'arrival' taken from the narration
const layers = [
  geoLayer(lakes, { fill: '#8eb8c7', stroke: '#386580', width: 2 }),
  geoLayer(channels, { stroke: '#386580', width: 4, minZoom: 1200 }),
];
function chart(ctx, { t, q }) {
  const v = mapView(tex, { base: 'local', layers, lon: port[0], lat: port[1],
    lat0: port[1], zoom: 1400 + 300 * q, rot: -2 });
  v.draw(ctx);
  const tip = lineOn(ctx, t, v, course, arrival - 2, 2);
  if (tip) v.clip(ctx, () => pin(ctx, t, tip, arrival - 2));
}
```

`lineOn` reveals a path by projected distance and returns its current screen tip. Attach moving cargo there. `areaOn` fills a region, `km` measures great-circle distance and `camera` from `geo.js` moves the map. Route length follows the individual segments. Check travel corridors against sources.

For a boundary known only from a published figure, use `tools/georef.py` with control points distributed across the original. Keep residuals, explain simplification and show the source. Inspect the render at each scale and through zooms. Layer bounds only flag obvious misses. Verify connected water, coastlines, roads, labels and relative positions visually. A generated landscape alone cannot establish geography.
