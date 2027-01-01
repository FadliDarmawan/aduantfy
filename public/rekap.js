const $=id=>document.getElementById(id);
const el=(tag,isi,attr={})=>{const e=Object.assign(document.createElement(tag),attr);e.append(...[].concat(isi??[]));return e};
function gambar(d){
  $('periode').textContent=d.periode;
  $('data').replaceChildren(
    el('div',d.ringkas.map(([n,v])=>el('div',[el('b',v),n])),{className:'ringkas'}),
    ...d.tabel.flatMap(t=>[el('h2',t.judul),t.baris.length?el('div',el('table',[el('thead',el('tr',t.kepala.map(k=>el('th',k)))),el('tbody',t.baris.map(b=>el('tr',b.map(c=>el('td',String(c))))))]),{className:'gulir'}):el('p','Tidak ada aduan pada periode ini.')]));
}
