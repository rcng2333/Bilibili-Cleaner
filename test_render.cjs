// Exercise the exact list callbacks and Vue helpers with synthetic rows.
// Stub VNode constructors, network-free, no app startup or account access.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const code = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const noop = () => {};
const id = x => x;
let builds = 0;
const el = (tag, props, children) => {
  if (tag === "div") builds++;
  return { tag, props, children };
};
const ctx = vm.createContext({
  Re: Array.isArray, Ms: (x, y) => !Object.is(x, y), cs: 0,
  g: el, D: el, Q: el, w: el, d: id, b: id, m: noop, h: noop, ie: id,
  Ml: id, ae: id, ye: id, ReDirective: noop, Z: noop, N: id, H: noop,
  he: "fragment", Te: "card", De: "video", nv: "hidden",
  v: {value: []}, ge: [], t: 5, n: "dark", j: {isLogin:true}, k: {},
  C: [], u: {value:[]}, Ce:200, ya:id
});
function evaluate(source) {
  return vm.runInContext(source, ctx, {timeout: 3000});
}
evaluate(code.list + ";" + code.equal + ";const Pe=AE,se=AE,bcSameMemo=_m;");
for (const kind of ["home","video"]) {
  for (const variant of ["Before","After"]) {
    const home = kind === "home";
    const rows = Array.from({length:315}, (_,i)=>({bvid:"bv"+i,aid:i}));
    const list = rows.slice(0,300);
    ctx.v.value = ctx.C = list;
    ctx.ge = [];
    ctx.t = home ? 5 : {classKey:"video"};
    ctx.d = home ? id : [];
    const render = evaluate("()=>"+code[kind+variant]);
    const first = render();
    builds = 0;
    list.push(...rows.slice(300));
    const next = render();
    assert.equal(next.length, 315);
    assert.equal(builds,variant==="Before"?315:15);
    console.log(kind,variant,"card factories on append:",builds);
    if (variant==="Before") continue;
    assert.equal(first[14],next[14]);
    if (home) {
      list[14].isDisliked = true;
      const hidden = render();
      assert.notEqual(hidden[14],next[14]);
      assert.equal(hidden[13],next[13]);
      ctx.n="light";
      const light=render();
      assert.notEqual(light[13],hidden[13]);
      ctx.t=4;
      const narrow=render();
      assert.ok(narrow[314].props.class[1].hide);
      list.push({bvid:"new"});
      assert.ok(!render()[314].props.class[1].hide);
      ctx.j.isLogin=false;
      assert.notEqual(render()[13],narrow[13]);
    } else {
      ctx.t.classKey="other";
      assert.notEqual(render()[13],next[13]);
    }
    list.splice(0,list.length,{bvid:"replacement",aid:0});
    assert.notEqual(render()[0],next[0]);
    assert.equal((home?ctx.ge:ctx.d).bcFeed.length,1);
  }
}
const cb=evaluate("(()=>{"+code.handlers+";return bcRemove})()");
const row={},other={};
ctx.u.value=[row];
const remove=cb(row);
ctx.u.value.unshift(other);
assert.equal(cb(row),remove);
remove(null);
remove(null);
assert.deepEqual(ctx.u.value,[other]);
for(const variant of ["Before","After"]){
  let state=0, writes=0;
  ctx.I={get value(){return state},set value(n){state=n;writes++}};
  ctx.w={value:{scrollTop:0}};
  const scroll=evaluate(code["buttons"+variant]);
  for(let i=1;i<=1200;i++){
    const pos=i<=600?i:1200-i;
    ctx.w.value.scrollTop=pos;
    scroll();
    assert.equal(state>200,pos>200);
  }
  assert.equal(writes,variant==="Before"?1200:2);
  console.log(variant,"back-to-top reactive assignments:",writes);
}
