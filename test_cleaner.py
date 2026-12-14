"""Round-trip test. All writes go to the temporary fixture directory."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import cleaner as c


class LocalBuild(TestCase):
    def test_shortcuts(self):
        for action in ("apply", "check", "restore"):
            wrapper = (c.ROOT / (action.title() + ".cmd")).read_text(encoding="ascii")
            self.assertIn("python -X utf8 cleaner.py " + action, wrapper.splitlines())
            self.assertIn("exit /b %result%", wrapper)

    def test_unknown_build(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            target = folder / c.ASAR.name
            with patch.multiple(c, ASAR=target, RESOURCE=folder, STATE=folder / "state.json"):
                with self.assertRaisesRegex(ValueError, "版本文件"):
                    c.run("check")
                (folder / ".version").write_text("1.21.1")
                with self.assertRaisesRegex(ValueError, "资源包"):
                    c.run("apply")
                target.write_bytes(b"different build")
                with self.assertRaisesRegex(ValueError, "指纹"):
                    c.run("apply")
                self.assertEqual(target.read_bytes(), b"different build")

    def test_round_trip(self):
        original = c.BACKUP.read_bytes()
        self.assertEqual(c.sha(original), c.ORIGINAL)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            target = folder / c.ASAR.name
            saved = folder / "backup" / c.BACKUP.name
            version = folder / ".version"
            version.write_text("1.21.1")
            target.write_bytes(original)
            with patch.multiple(c, ASAR=target, RESOURCE=folder, BACKUP=saved,
                                STATE=saved.with_suffix(".json")), patch.object(c, "ensure_closed"):
                c.run("apply")
                modified = target.read_bytes()
                self.assertNotEqual(c.sha(modified), c.ORIGINAL)
                self.assertEqual(c.sha(saved.read_bytes()), c.ORIGINAL)
                c.run("apply")
                self.assertEqual(c.sha(target.read_bytes()), c.sha(modified))
                _, entries, body = c.parse(modified)
                def asset(name):
                    return bytes(c.chunk(body, entries["render/assets/" + name])).decode()
                home = asset("index.1f1d2768.js")
                self.assertNotIn('"data-fold-key":"selected"', home)
                self.assertNotIn('"data-fold-key":"upload"', home)
                self.assertNotIn(r'upload:{label:"\u6295\u7A3F"', home)
                self.assertNotIn('router:"HomeHots"', home)
                self.assertIn('router:"HomeRecommends"},{key:"4"', home)
                self.assertEqual(home.count('class:"bc-home-channels"'), 1)
                self.assertNotIn(r'selected:{label:"\u7CBE\u9009"', home)
                self.assertIn('[[De,St("home")]]),ye(u("li",b4,', home)
                self.assertIn('[[De,St("dynamic")]]),ye(u("li",{"data-fold-key":"mine"', home)
                self.assertIn('[[De,St("mine")]]),ye(u("li",G4,', home)
                self.assertIn('to:".bc-avatar-slot"', home)
                self.assertIn('to:".bc-theme-slot"', home)
                self.assertIn('class:"bc-avatar-slot no_drag"', home)
                self.assertIn('class:"bc-theme-slot"}),v(R)?', asset("App.27001beb.js"))
                self.assertIn('!l.value&&!f.value&&h.value&&J(D.LOAD_MORE)', home)
                self.assertIn('"item-num":v.value.length?d(t):20', home)
                for code in (home, asset("AllFeedFragment.22b04d9a.js"), asset("Dynamic.dd2bc532.js")):
                    self.assertNotIn('preloadBottom:', code)
                self.assertIn('preloadBottom:{type:Number,default:80}', asset('App.27001beb.js'))
                self.assertIn('t.data.autoplay)', home)
                css = asset("global.3659c5e2.css")
                self.assertIn('.app_dynamic .dyn_all_scroll .feed_fragment--inner', css)
                self.assertIn('repeat(auto-fill, minmax(min(388px, 100%), 1fr))', css)
                self.assertIn('.app_dynamic .feed_fragment--inner > .dynamic_card', css)
                live = asset("AllFeedFragment.22b04d9a.js")
                self.assertIn(c.WATERFALL, live)
                self.assertIn('onVnodeMounted:bcWatchCard,onVnodeBeforeUnmount:bcForgetCard', live)
                self.assertIn('grid-auto-rows: 4px', css)
                self.assertIn('grid-row-end: span var(--bc-rows, 90)', css)
                self.assertIn('class:"feed_fragment--inner p_relative"', live)
                self.assertIn('h.value=!!F&&F<840', live)
                dynamic = asset("Dynamic.dd2bc532.js")
                self.assertEqual(dynamic.count('class:"bc-dynamic-channels"'), 1)
                self.assertIn('.header_slot.bc-dynamic-channels', css)
                self.assertNotIn('bc-home-channels', dynamic)
                self.assertIn('active:t.active&&!t.hostMid,liveList:e.value,liveLoading:A.value,'
                              '"page-key":"dynamic-all","class-key":"all"', dynamic)
                self.assertIn('active:t.active&&!!t.hostMid,"page-key":"dynamic-all",'
                              '"class-key":"up","host-mid":p.value},null,8,["active","host-mid"]', dynamic)
                self.assertIn('"data-tp":"dynLiveUp","data-scroll":"x"', live)
                self.assertIn(':has(.bc-home-channels:hover)', css)
                self.assertIn('.header_search--input:is(:hover,:focus-within)', css)
                self.assertNotIn('image:hover { box-shadow: var(--bc-shadow)', css)
                self.assertNotIn('__image--wrap { overflow: hidden; }', css)
                self.assertIn('e.isShowHistory||e.keyword||e.isShowKb', home)
                search = asset("search.60206e83.js")
                self.assertEqual(search.count('filter(item=>!item.isAd&&!/(picture|video)_ad/'), 2)
                self.assertNotIn('.show_search_ad', search)
                self.assertNotIn('Q(Cw),Q(n5)', asset("player.262f2352.js"))
                self.assertIn('E.value=null,g.value=!1;let Xe=await Z(j)', asset("index.2ab3be69.js"))
                self.assertIn('vipStatus&&t("div",{class:"mine-right"', asset("Mine.1126090e.js"))
                # Exercise the same in-place upgrade as the installed v1 build.
                target.write_bytes(b"previous patch")
                previous = c.sha(target.read_bytes())
                c.STATE.write_text(json.dumps({"original": c.ORIGINAL, "patched": previous}))
                c.run("apply")
                self.assertEqual(c.sha(target.read_bytes()), c.sha(modified))
                self.assertEqual(c.sha(saved.read_bytes()), c.ORIGINAL)
                # An update or an unrelated modification must prevent overwrites.
                version.write_text("1.22.0")
                with self.assertRaises(ValueError):
                    c.run("restore")
                version.write_text("1.21.1")
                target.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    c.run("restore")
                self.assertEqual(target.read_bytes(), b"changed")
                target.write_bytes(modified)
                c.run("restore")
                self.assertEqual(c.sha(target.read_bytes()), c.ORIGINAL)
                c.run("restore")

    def test_feed_filter(self):
        _, entries, body = c.parse(c.BACKUP.read_bytes())
        js = c.changes(entries, body)["render/assets/index.1f1d2768.js"].decode()
        start = js.index("const seenBvid=")
        end = js.index(".map((de,be)=>V0(", start)
        # Execute only the new filter with synthetic records. Count property
        # reads instead of timing the test on a particular processor.
        script = """
        const assert=require('node:assert/strict');
        let reads=0;
        const v={value:Array.from({length:1000},(_,i)=>({get bvid(){reads++;return i}}))};
        const ge={item:[{goto:'ad'}, {goto:'av',bvid:12},{goto:'live',bvid:12},
                        {goto:'av',bvid:1001},{goto:'ad',bvid:1002},{goto:'av',bvid:1003}]};
        """ + js[start:end] + """;
        assert.deepEqual(Te,[ge.item[2],ge.item[3],ge.item[5]]);
        assert.equal(reads,1000);
        """
        subprocess.run(["node.exe"], input=script.encode(), check=True)

    def test_vue_lists(self):
        original = c.BACKUP.read_bytes()
        self.assertEqual(c.sha(original), c.ORIGINAL)
        _, entries, body = c.parse(original)
        updates = c.changes(entries, body)
        def snippet(name, start, end, patched=True):
            key = "render/assets/" + name + ".js"
            code = (updates[key] if patched else bytes(c.chunk(body, entries[key]))).decode()
            offset = code.index(start)
            return code[offset:code.index(end, offset)]
        js = "index.2ab3be69"
        snippets = {
            "list": snippet(js, "function AE(e,t,n,s){let r;const i=n&&n[s]", "function IE("),
            "equal": snippet(js, "function _m(e,t){const n=e.memo", "const bm="),
            "handlers": snippet("AllFeedFragment.22b04d9a", "const bcHandlers=", ";return _e.on"),
        }
        for label, name, start, end in [
            ("home", "index.1f1d2768", "Pe(v.value,(me,pe", ",128)),!d(p)||l.value?"),
            ("video", "Dynamic.dd2bc532", "se(b(C),(c,x", ',128))])]),_:1},8,["class","status"'),
            ("buttons", "App.27001beb", "()=>{const{scrollTop:A}=ya(w.value);", ",nt=ct(")
        ]:
            for patched in [False, True]:
                snippets[label + ("After" if patched else "Before")] = snippet(name, start, end, patched)
        subprocess.run(["node.exe", str(c.ROOT / "test_render.cjs")],
                       input=json.dumps(snippets).encode(), check=True)


if __name__ == "__main__":
    main()
