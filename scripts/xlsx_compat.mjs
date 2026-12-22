// The bundled evaluator does not implement HYPERLINK. Its diagnostic must not
// become an OOXML t="e" value: Excel accepts only its error tokens there.
// Normalize only our generated link cells, preserving formulas and all other
// package contents. Do this on export bytes before saving, never on user files.
export async function hyperlinkCaches(data, JSZip, links) {
  if (!links.length) return data;
  const zip = await JSZip.loadAsync(data);
  const name = 'xl/worksheets/sheet1.xml'; // Jobs is created first by the builder.
  const part = zip.file(name);
  if (!part) throw new Error('Exported Jobs worksheet XML is missing');
  const expected = new Map(links.map(link => [link.ref, link]));
  const seen = new Set();
  const escape = text => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&apos;');
  const decode = text => text.replace(/&(amp|lt|gt|quot|apos|#\d+|#x[\da-f]+);/gi, (entity, key) => {
    if (key.startsWith('#')) return String.fromCodePoint(key[1].toLowerCase() === 'x' ? parseInt(key.slice(2), 16) : Number(key.slice(1)));
    return { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" }[key.toLowerCase()];
  });
  const xml = (await part.async('string')).replace(/<((?:[\w.-]+:)?c)\b([^>]*?)(?:\/>|>([\s\S]*?)<\/\1\s*>)/g, (cell, tag, attrs, body) => {
    const ref = attrs.match(/\br="([^"]+)"/)?.[1];
    const link = expected.get(ref);
    if (!link) return cell;
    if (seen.has(ref)) throw new Error(`Duplicate exported hyperlink cell ${ref}`);
    const prefix = tag.slice(0, -1);
    const formula = body?.match(new RegExp(`<${prefix}f(?:\\s[^>]*)?>([\\s\\S]*?)<\\/${prefix}f>`));
    if (!formula || decode(formula[1]) !== link.formula.slice(1)) throw new Error(`Unexpected exported hyperlink formula at ${ref}`);
    seen.add(ref);
    const value = new RegExp(`<${prefix}v(?:\\s[^>]*)?>([\\s\\S]*?)<\\/${prefix}v>|<${prefix}v\\s*/>`, 'g');
    body = body.replace(value, '');
    // SpreadsheetML orders the cached value after the formula.
    body = body.replace(formula[0], () => formula[0] + `<${prefix}v>${escape(link.label)}</${prefix}v>`);
    attrs = attrs.replace(/\s+t="[^"]*"/g, '');
    return `<${tag}${attrs} t="str">${body}</${tag}>`;
  });
  if (seen.size !== expected.size) throw new Error('Exported hyperlink cells are missing');
  zip.file(name, xml);
  return zip.generateAsync({ type: 'uint8array', compression: 'DEFLATE' });
}
