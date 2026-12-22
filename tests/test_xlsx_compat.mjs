import assert from 'node:assert/strict';
import { loadRuntime } from '../scripts/build_tracker.mjs';
import { hyperlinkCaches } from '../scripts/xlsx_compat.mjs';

const { JSZip } = await loadRuntime();
const formula = '=HYPERLINK("https://example.com?a=1&b=2","Apply")';
const links = [{ ref: 'T9', formula, label: 'Apply' }];
const otherCell = '<x:c r="K9" s="10"/><x:c r="L9" s="10" t="n"><x:v>35000</x:v></x:c>';
const sheet = '<x:worksheet xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><x:sheetData><x:row r="9">'
  + otherCell + '<x:c r="T9" s="12" t="e"><x:f>HYPERLINK("https://example.com?a=1&amp;b=2","Apply")</x:f>'
  + '<x:v>HYPERLINK is not implemented.</x:v></x:c></x:row></x:sheetData></x:worksheet>';
const zip = new JSZip();
zip.file('xl/worksheets/sheet1.xml', sheet);
zip.file('xl/worksheets/sheet2.xml', '<unmodified/>');
zip.file('binary.dat', Uint8Array.of(0, 255, 1));
const data = await zip.generateAsync({ type: 'uint8array' });
const fixed = await hyperlinkCaches(data, JSZip, links);
const result = await JSZip.loadAsync(fixed);
const xml = await result.file('xl/worksheets/sheet1.xml').async('string');
assert.ok(xml.includes(otherCell));
assert.ok(xml.includes('<x:c r="T9" s="12" t="str">'));
assert.ok(xml.includes('<x:v>Apply</x:v>'));
assert.ok(xml.includes('<x:f>HYPERLINK("https://example.com?a=1&amp;b=2","Apply")</x:f>'));
assert.ok(!xml.includes('not implemented'));
assert.equal(await result.file('xl/worksheets/sheet2.xml').async('string'), '<unmodified/>');
assert.deepEqual(await result.file('binary.dat').async('uint8array'), Uint8Array.of(0, 255, 1));
const twice = await JSZip.loadAsync(await hyperlinkCaches(fixed, JSZip, links));
assert.equal(await twice.file('xl/worksheets/sheet1.xml').async('string'), xml);
assert.equal(await hyperlinkCaches(data, JSZip, []), data);
await assert.rejects(hyperlinkCaches(data, JSZip, [{ ...links[0], formula: '=Unexpected()' }]), /Unexpected exported hyperlink/);
await assert.rejects(hyperlinkCaches(data, JSZip, [{ ...links[0], ref: 'T10' }]), /hyperlink cells are missing/);
console.log('Hyperlink cache normalization passed: formulas, unrelated content, idempotence and fail-closed checks.');
