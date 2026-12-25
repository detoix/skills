// Compile once per scene. Keep original geographic coordinates so moving the camera needs only one transform.
// Use a separate styled layer for each theme, e.g. water polygons or railway lines.
export function geoLayer(data, { stroke, width = 3, fill, minZoom = 0, maxZoom = Infinity }) {
  const paths = [];
  let west = Infinity, south = Infinity, east = -Infinity, north = -Infinity;
  function collect(geometry) {
    if (geometry?.type === 'FeatureCollection') return geometry.features.forEach(collect);
    if (geometry?.type === 'Feature') return collect(geometry.geometry);
    const { type, coordinates } = geometry ?? {};
    if (type === 'MultiLineString' || type === 'MultiPolygon') {
      return coordinates.forEach((part) => collect({ type: type.slice(5), coordinates: part }));
    }
    const closed = type === 'Polygon';
    if (!closed && type !== 'LineString') throw new Error('Expected line or polygon GeoJSON, got ' + type);
    if (!(stroke || (closed && fill))) throw new Error('Missing layer style for ' + type);
    const rings = closed ? coordinates : [coordinates];
    if (!rings.length) throw new Error('Empty polygon');
    const path = new Path2D();
    for (const points of rings) {
      if (points.length < (closed ? 3 : 2)) throw new Error('Insufficient coordinates for ' + type);
      points.forEach(([lon, lat], index) => {
        if (!Number.isFinite(lon) || !Number.isFinite(lat) || Math.abs(lon) > 180 || Math.abs(lat) > 90) {
          throw new Error('Expected [longitude, latitude] in degrees');
        }
        west = Math.min(west, lon); east = Math.max(east, lon);
        south = Math.min(south, lat); north = Math.max(north, lat);
        if (index) path.lineTo(lon, lat);
        else path.moveTo(lon, lat);
      });
      if (closed) path.closePath();
    }
    paths.push({ path, closed });
  }
  collect(data);
  if (!paths.length) throw new Error('Empty geographic layer');
  function visible(zoom, left, bottom, right, top) {
    return zoom >= minZoom && zoom < maxZoom && west <= right && east >= left && south <= top && north >= bottom;
  }
  function draw(ctx, matrix) {
    ctx.save();
    ctx.lineJoin = ctx.lineCap = 'round';
    ctx.lineWidth = width;
    if (fill) ctx.fillStyle = fill;
    if (stroke) ctx.strokeStyle = stroke;
    for (const { path, closed } of paths) {
      const projected = new Path2D();
      projected.addPath(path, matrix);
      if (closed && fill) ctx.fill(projected, 'evenodd');
      if (stroke) ctx.stroke(projected);
    }
    ctx.restore();
  }
  return { visible, draw };
}
