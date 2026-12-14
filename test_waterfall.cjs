// Check actual Chromium grid placement in an isolated page with mock content.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require('playwright');

async function testHeader(page) {
    await page.setContent(`<style>
        .header_slot {position:fixed;display:flex;left:200px;width:calc(100% - 680px)}
        .header_search--input {position:fixed;right:var(--win_btns_width);width:300px}
        .header_search {--win_btns_width:180px}
        </style><div class="app_layout--content">
        <div class="header_slot bc-dynamic-channels"><div style="width:124px">综合 视频</div></div>
        <div class="header_search"><div class="header_search--input"></div></div>
        </div>`);
    await page.addStyleTag({path: __dirname + '/theme.css'});
    for (const width of [800, 900, 1024, 1514, 2048]) {
        await page.setViewportSize({width, height:800});
        const [center, gap] = await page.evaluate(()=>{
            const tabs = document.querySelector('.header_slot div').getBoundingClientRect();
            const search = document.querySelector('.header_search--input').getBoundingClientRect();
            return [(tabs.left+tabs.right)/2,search.left-tabs.right];
        });
        assert.equal(center, width/2);
        assert.ok(gap >= 16);
    }
    console.log('Dynamic header centered and clear of search at five widths.');
}

async function test(page) {
    await page.setContent(`<style>* {box-sizing:border-box}
      .dynamic_card {width:595px;padding:20px 20px 0}
      .feed_fragment--inner {width:595px;min-height:900px;display:flex;align-items:center}
      </style><main class="app_dynamic"><div class="dyn_all_scroll">
        <section class="feed_fragment--inner" style="width:1362px"></section>
      </div></main>`);
    await page.addStyleTag({path: __dirname + '/theme.css'});
    await page.addScriptTag({content: fs.readFileSync(0, 'utf8')});
    await page.evaluate(() => {
        window.feed = document.querySelector('section');
        window.append = heights => {
            for (const h of heights) {
                const el = document.createElement('article');
                el.className = 'dynamic_card';
                el.innerHTML = '<div style="height:'+h+'px"></div><footer class="dynamic_card_module_stat"></footer>';
                feed.append(el);
                bcWatchCard({el});
            }
        };
        append([426, 330, 284, 284, 284, 542, 123.5, 300, 185]);
    });
    async function verify(cols) {
        const rects = await page.evaluate(async () => {
            for (let n = 0; n < 3; n++) await new Promise(requestAnimationFrame);
            const root = feed.getBoundingClientRect();
            return Array.from(feed.children, card => {
                const r = card.getBoundingClientRect();
                const controls = card.lastChild.getBoundingClientRect();
                return {x:r.x-root.x, y:r.y-root.y, bottom:r.bottom-root.y,
                    remaining:root.bottom-r.bottom, blank:controls.top-card.firstChild.getBoundingClientRect().bottom};
            });
        });
        const starts = [...new Set(rects.map(r=>r.x))].sort((a,b)=>a-b);
        assert.equal(starts.length, cols);
        const next = Array(cols).fill(0);
        for (const r of rects) {
            assert.equal(r.blank, 0);
            assert.ok(r.remaining >= 0);
            const y = Math.min(...next);
            const col = next.indexOf(y);
            assert.equal(r.x, starts[col]);
            assert.equal(r.y, y);
            next[col] = Math.ceil((r.bottom+12)/4)*4;
        }
        return rects;
    }
    const first = await verify(3);
    console.log('First six top offsets:', first.slice(0,6).map(r=>r.y));
    await page.evaluate(()=>append(Array.from({length:300},(_,i)=>120+(i*97)%500)));
    assert.deepEqual((await verify(3)).slice(0,9).map(r=>r.y),first.map(r=>r.y));
    await page.evaluate(()=>feed.children[2].firstChild.style.height='730.5px');
    await verify(3);
    await page.evaluate(()=>{
        const el = feed.children[2];
        bcForgetCard({el});
        el.remove();
        feed.style.width='950px';
    });
    await verify(2);
    await page.evaluate(()=>feed.style.width='495px');
    await verify(1);
    await page.evaluate(()=>feed.style.width='1362px');
    await verify(3);
    await page.evaluate(()=>{
        const wrapper = document.createElement('div');
        wrapper.className = 'feed_fragment--wrapper';
        wrapper.style.cssText = 'display:flex;width:1694px';
        feed.replaceWith(wrapper);
        feed.style.removeProperty('width');
        const anchor = document.createElement('div');
        anchor.className = 'feed_fragment--anchor';
        wrapper.append(anchor);
        wrapper.append(feed);
        wrapper.insertAdjacentHTML('beforeend', `<div class="dynamic_live">
          <div class="dynamic_live--inner"><div><h3 class="dynamic_live--item">Live</h3></div>
          <div class="dynamic_live--ups">${'<div class="dynamic_live--item">Test</div>'.repeat(12)}</div>
          </div></div>`);
    });
    await verify(4);
    // The live strip used to observe wrapper height changes caused by
    // writing card spans from within a ResizeObserver callback.
    await page.evaluate(()=>{
        window.widthSamples = [];
        window.resizeErrors = [];
        window.addEventListener("error", e => {
            if (e.message.includes("ResizeObserver")) resizeErrors.push(e.message);
        });
        window.watchWidth = new ResizeObserver(([entry]) => widthSamples.push(entry.contentRect.width));
        watchWidth.observe(document.querySelector('.feed_fragment--anchor'));
    });
    await verify(4);
    await page.evaluate(()=>append([700, 900, 125, 980, 1410, 812]));
    await verify(4);
    assert.deepEqual(await page.evaluate(()=>[widthSamples.length, widthSamples[0]===feed.offsetWidth,resizeErrors]),[1,true,[]]);
    for (const width of [1694, 940, 620]) {
        const layout = await page.evaluate(async width=>{
            feed.parentElement.style.width = width+'px';
            await new Promise(requestAnimationFrame);
            await new Promise(requestAnimationFrame);
            const live = document.querySelector('.dynamic_live');
            const list = document.querySelector('.dynamic_live--ups');
            live.classList.toggle('dynamic_live--small', width<900);
            for (const item of list.children) item.classList.toggle('live-item-sm', width<900);
            list.scrollLeft = 200;
            return [live.offsetWidth===feed.offsetWidth,
                    live.getBoundingClientRect().bottom < feed.getBoundingClientRect().top,
                    list.scrollLeft>0, list.scrollHeight===list.clientHeight];
        },width);
        assert.deepEqual(layout,[true,true,true,true]);
    }
    await verify(1);
    await page.evaluate(()=>document.querySelector('.dynamic_live').remove());
    await verify(1);
    assert.deepEqual(await page.evaluate(()=>[widthSamples.length,resizeErrors,feed.offsetTop===feed.parentElement.offsetTop+16]),[3,[],true]);
    console.log('Passed append, expand, remove, resize and card spacing checks.');
}
(async()=>{
    const browser = await chromium.launch({channel:'msedge',headless:true});
    try {
        await testHeader(await browser.newPage());
        await test(await browser.newPage());
    }
    finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
