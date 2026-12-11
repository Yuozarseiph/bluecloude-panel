import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';

const css = readFileSync(new URL('../src/styles.css', import.meta.url), 'utf8');
function tokens(selector) {
  const start = css.indexOf(`${selector} {`);
  assert.ok(start >= 0, `Missing ${selector}`);
  const block = css.slice(start, css.indexOf('}', start));
  return Object.fromEntries([...block.matchAll(/--([\w-]+):\s*(#[\da-fA-F]{3,6})\b/g)].map(([,key,color])=>[key,color]));
}
function luminance(color) {
  assert.ok(color, 'Missing color');
  let hex = color.slice(1);
  if (hex.length === 3) hex = [...hex].map(v=>v+v).join('');
  const rgb = [0,2,4].map(i=>parseInt(hex.slice(i,i+2),16)/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4);
  return rgb[0]*0.2126 + rgb[1]*0.7152 + rgb[2]*0.0722;
}
function contrast(a,b) {const l=[luminance(a),luminance(b)].sort((x,y)=>x-y);return (l[1]+0.05)/(l[0]+0.05);}
for (const [theme, selector] of [['light',':root'],['dark','[data-theme="dark"]']]) {
  test(`${theme}: enabled text and shared control contrast`,()=>{
    const t=tokens(selector);
    for (const fg of ['text','text-muted','accent','danger','success']) {
      for (const bg of ['bg','surface','accent-soft']) {
        assert.ok(contrast(t[fg],t[bg])>=4.5,`${fg}/${bg} below 4.5:1`);
      }
    }
    for (const bg of ['bg','surface','accent-soft']) assert.ok(contrast(t['control-border'],t[bg])>=3,`control/${bg} below 3:1`);
    for (const bg of ['accent','accent-hover']) assert.ok(contrast(t['on-accent'],t[bg])>=4.5,`button/${bg} below 4.5:1`);
  });
}
