"""Bilibili Cleaner for Windows. Supports one verified 1.21.1 resource build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
RESOURCE = Path(os.environ.get("APPDATA", "")) / "bilibili" / "resource"
ASAR = RESOURCE / "f9b609ed99160d8c.asar"
ORIGINAL = "6e89d29cf997a2a53dbd717e1819dd5993e94380a7f5ee266ad84ad74ae0bc16"
BACKUP = ROOT / "backup" / "1.21.1" / ASAR.name
STATE = BACKUP.with_suffix(".json")
UPDATER = "node_modules/electron-updater/out/AppUpdater.js"
SETTINGS = "render/assets/Settings.2c3595c5.js"
PAUSE_MARK = "Bilibili Cleaner: update check paused"

FETCH = "node_modules/node-fetch/lib/index.js"

# Only the desktop app config has this top-level rollout list. Leave
# unfamiliar shapes untouched, including mixed arrays and nested fields.
PATCH_FILTER = """
function bcPauseDesktopPatches(config) {
    const list = config && config.patchInfo;
    if (Array.isArray(list) && list.length && list.every(p => p &&
        typeof p.v === "string" && typeof p.on === "boolean" &&
        typeof p.s === "string" && typeof p.b === "string" &&
        Number.isInteger(p.bc) && typeof p.sv === "string" &&
        typeof p.ev === "string" && Number.isInteger(p.fix))) {
        config.patchInfo = [];
    }
    return config;
}
"""

# Vue 3.2.37's compiled v-for + v-memo convention. renderList passes the
# previous VNode at this position as argument four and replaces its old array
# at the end of each render. Use the component instance's own render cache.
MEMO_IMPORT = 'import{eV as bcSameMemo}from"./index.2ab3be69.js";'
HOME_KEYS = ('[me,pe,me.bvid,me.cardType,me.isDisliked,me.dislikeType,me.adReportData,'
             'd(t),d(n),d(j).isLogin,d(k),!!(d(t)<5&&v.value.length%4&&pe>=v.value.length-2)]')
VIDEO_KEYS = '[c,x,c.aid,t.classKey]'

# Reuse the browser's visibility snapshot for the feedback menu position.
# Keep the original margin, threshold and Vue post-render ref lifecycle.
FEED_VISIBILITY = """
const bcVideoRoots = new WeakMap();
function bcVideoLeft(el, visible, rootRef) {
    const left = he(150);
    const margin = rootRef ? "50px" : "0px";
    const stop = gt(() => [ni(el), ni(rootRef)], ([target, root], old, cleanup) => {
        if (!target) return;
        const key = root || document;
        let pools = bcVideoRoots.get(key);
        if (!pools) bcVideoRoots.set(key, pools = new Map());
        let pool = pools.get(margin);
        if (!pool) {
            const cards = new Map();
            const observer = new IntersectionObserver(entries => {
                for (const entry of entries) {
                    const card = cards.get(entry.target);
                    if (!card) continue;
                    if (entry.isIntersecting) card.left.value = entry.boundingClientRect.x;
                    card.visible.value = entry.isIntersecting;
                }
            }, {root:root || null, rootMargin:margin, threshold:0.1});
            pools.set(margin, pool = {cards, observer});
        }
        pool.cards.set(target, {left, visible});
        pool.observer.observe(target);
        cleanup(() => {
            pool.cards.delete(target);
            pool.observer.unobserve(target);
            if (!pool.cards.size) {
                pool.observer.disconnect();
                pools.delete(margin);
            }
        });
    }, {immediate:true, flush:"post"});
    ms(stop);
    return {cardLeft:left};
}
"""

# Measure just the changed cards, without forcing layout or watching scroll.
# Vue's vnode hooks receive the component's root element as vnode.el.
WATERFALL = """
const bcCardSizes = new ResizeObserver(entries => {
    for (const {target, borderBoxSize} of entries) {
        const height = borderBoxSize[0].blockSize;
        if (height > 0) {
            const rows = Math.ceil((height + 12) / 4);
            if (target.style.getPropertyValue("--bc-rows") !== String(rows))
                target.style.setProperty("--bc-rows", String(rows));
        }
    }
});
function bcWatchCard({el}) {
    if (el.matches(".app_dynamic .dyn_all_scroll .feed_fragment--inner > .dynamic_card"))
        bcCardSizes.observe(el, {box:"border-box"});
}
function bcForgetCard({el}) {
    bcCardSizes.unobserve(el);
}
"""


def memo_list(source, start, end, keys, cache):
    """Wrap one existing card factory, keeping its markup and handlers intact."""
    check(source.count(start) == source.count(end) == 1, "找不到唯一的列表渲染函数")
    left = source.index(start) + len(start)
    right = source.index(end, left)
    factory = source[left:right]
    check(factory.startswith("(") and factory.endswith(")"), "列表渲染函数结构不匹配")
    wrapped = (start.removesuffix(")=>") + ",bcUnused,bcPrev)=>{"
               f"const bcKeys={keys};"
               "if(bcPrev&&bcSameMemo(bcPrev,bcKeys))return bcPrev;"
               f"const bcNode={factory};bcNode.memo=bcKeys;return bcNode"
               f'}},{cache},"bcFeed")')
    return MEMO_IMPORT + source[:left-len(start)] + wrapped + source[right+1:]


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse(data):
    # Each ASAR header contains two Chromium pickles. No files are extracted.
    prefix, size, payload, length = struct.unpack_from("<4I", data)
    check(prefix == 4 and size == payload + 4 and 0 <= payload - length - 4 <= 3,
          "ASAR 头格式不匹配")
    header = json.loads(data[16:16+length])
    entries = {}
    def visit(folder, path):
        for name, item in folder["files"].items():
            if "files" in item:
                visit(item, path + name + "/")
            else:
                entries[path + name] = item
    visit(header, "")
    return header, entries, memoryview(data)[8+size:]


def chunk(body, entry):
    start = int(entry["offset"])
    return body[start:start+entry["size"]]


def edit(source, old, new, count=1):
    check(source.count(old) == count, f"组件特征不匹配，已停止操作：{old[:45]}")
    return source.replace(old, new)


def relocate_controls(source):
    # Use the existing Vue components, refs and click handlers. Header and
    # FixedButtons mount after Sidebar, so wait for its mounted hook first.
    def control(first, key):
        last = f'[[De,St("{key}")]])'
        check(source.count(first) == source.count(last) == 1, "侧栏控件不匹配：" + key)
        start = source.index(first)
        return source[start:source.index(last, start)+len(last)]

    source = edit(source, 'let tt=null;nt(()=>{tt=new ResizeObserver(()=>Tn())',
                  'const bcReady=A(!1);let tt=null;nt(()=>{bcReady.value=!0,tt=new ResizeObserver(()=>Tn())')
    source = edit(source, ']),K7,u("div",W7,[C(H7,',
                  ']),u("ul",{class:"bc-avatar-slot no_drag"}),K7,u("div",W7,[C(H7,')
    for first, key, slot in [('ye(u("li",$4,', 'space', 'bc-avatar-slot'),
                             ('ye(u("li",{ref_key:"themeBtn"', 'theme', 'bc-theme-slot')]:
        node = control(first, key)
        source = edit(source, node,
                      f'bcReady.value?(m(),Q(ls,{{to:".{slot}"}},[{node}])):L("",!0)')

    settings = control('ye(u("li",G4,', 'settings')
    source = edit(source, settings + ',', '')
    mine = '[[De,St("mine")]])'
    return edit(source, mine, mine + ',' + settings)


def changes(entries, body):
    result = {}
    def patch(filename, *edits, memo=None):
        name = "render/assets/" + filename
        source = bytes(chunk(body, entries[name])).decode()
        for rule in edits:
            source = edit(source, *rule)
        if memo:
            source = memo_list(source, *memo)
        if filename == 'index.1f1d2768.js':
            source = relocate_controls(source)
        result[name] = source.encode()

    runtime = bytes(chunk(body, entries["render/assets/index.2ab3be69.js"]))
    check(b"_m as eV" in runtime and b"function _m(e,t){const n=e.memo" in runtime,
          "Vue 缓存函数不匹配")
    # FixedButtons only consumes the >200px boundary. Preserve the separate
    # per-route positions, which do need exact values when navigating back.
    patch("App.27001beb.js",
          ('v(R)?(m(),$(re,{key:6,content:', 'u("ul",{class:"bc-theme-slot"}),v(R)?(m(),$(re,{key:6,content:'),
          ('ze=()=>{const{scrollTop:A}=ya(w.value);I.value=A}',
           'ze=()=>{const{scrollTop:A}=ya(w.value);if((I.value>Ce)!==(A>Ce))I.value=A}'))
    # Only use the shared observer in the two video feeds. Leave player,
    # search, profile and library cards on their original lifecycle.
    observe = ('gs(H,([{isIntersecting:Ee}])=>{x.value=Ee},'
               't.rootRef&&{root:t.rootRef,rootMargin:"50px"})')
    patch("MoreFeedback.71cafeee.js",
          ('function gs(t,r,i={})', FEED_VISIBILITY + 'function gs(t,r,i={})'),
          (observe + ';const{cardLeft:W}=l_(H)',
           'const{cardLeft:W}=t.scrollWrap===".home_recommends"||'
           't.scrollWrap?.startsWith(".dyn_video_scroll.")?bcVideoLeft(H,x,t.rootRef):('
           + observe + ',l_(H))'),
          ('alt:t.alt,loading:t.loading,onload:f,onerror:u',
           'alt:t.alt,loading:t.loading,decoding:t.bfsStyle==="pc-common-cover-h"||'
           't.bfsStyle==="pc-dynamic-cover"?"async":"auto",onload:f,onerror:u'))
    # Keep the native scroll threshold and preview timing. A stable onRemove
    # prop prevents Vue updating every dynamic card on each list append.
    patch("AllFeedFragment.22b04d9a.js",
          ('const Mt=()=>{const e=K(!0);', WATERFALL + 'const Mt=()=>{const e=K(!0);'),
          ('d.isSpace||ge(C.value,o=>', 'd.isSpace||ge(C.value?.closest(".app_dynamic .dyn_all_scroll")?'
           'C.value.querySelector(":scope > .feed_fragment--anchor")||C.value:C.value,o=>'),
          ('"data-tp":"dynLiveUp","data-scroll":"y"', '"data-tp":"dynLiveUp","data-scroll":"x"'),
          ('const q=(a,m)=>{if(a){u.value=u.value.filter(a);return}',
           'const bcHandlers=new WeakMap(),bcRemove=item=>{'
           'if(!bcHandlers.has(item))bcHandlers.set(item,filter=>{'
           'const pos=u.value.indexOf(item);if(pos>=0)q(filter,pos)});'
           'return bcHandlers.get(item)},q=(a,m)=>{if(a){u.value=u.value.filter(a);return}'),
          ('data:L,onRemove:N=>q(N,A),onRefresh:R',
           'data:L,onRemove:bcRemove(L),onRefresh:R,onVnodeMounted:bcWatchCard,onVnodeBeforeUnmount:bcForgetCard'))
    # Only the combined feed receives the live strip. The author feed
    # uses the component's empty default, so it mounts no strip or spacer.
    patch("Dynamic.dd2bc532.js",
          ('w(Ne,null,{default:F(()=>[i("div",Xa,',
           'w(Ne,{class:"bc-dynamic-channels"},{default:F(()=>[i("div",Xa,'),
          ('active:t.active&&!!t.hostMid,liveList:e.value,liveLoading:A.value,"page-key":"dynamic-all"',
           'active:t.active&&!!t.hostMid,"page-key":"dynamic-all"'),
          ('["active","liveList","liveLoading","host-mid"]', '["active","host-mid"]'),
          memo=('se(b(C),(c,x)=>', '),128))])]),_:1},8,["class","status","active","feed-key"]',
                VIDEO_KEYS, 'd'))

    # Match the original cross-page duplicate rule without rescanning the
    # complete reactive list for each incoming video. Keep the client's order.
    patch("index.1f1d2768.js",
          # Keep the search controller mounted so shortcuts and search history
          # work. Only start its hidden document and readiness poll on demand.
          ('s=W(()=>`${location.origin}/search.html`),i=A(null),o=re(qi())',
           'bcSearchStarted=A(false),s=W(()=>bcSearchStarted.value?'
           '`${location.origin}/search.html`:null),i=A(null),o=re(qi())'),
          ('se(c,R=>{R&&(r.value=c.value),U(R)},{immediate:!0}),se(l,R=>{R?(t(),a(),',
           'se(c,R=>{R&&(r.value=c.value),bcSearchStarted.value&&U(R)},{immediate:!0}),'
           'se(l,R=>{R?(t(),a(),'),
          ('(y(),clearTimeout(x),n())}),Ge("window/focusChange",({data:R})=>{l.value',
           '(y(),clearTimeout(x),n())}),se(l,open=>{if(open&&!w.value){'
           'bcSearchStarted.value=true;U(c.value)}},{immediate:true}),'
           'Ge("window/focusChange",({data:R})=>{l.value'),
          ('window.handleSearchPageReady=()=>w.value=!0',
           'window.handleSearchPageReady=()=>{if(l.value&&!w.value)U(c.value)}'),
          ('u("div",a9,[w.value?L("",!0):', 'u("div",a9,[!bcSearchStarted.value||w.value?L("",!0):'),
          ('const Te=(ge.item||[]).filter(de=>de.goto!=="av"||v.value.every(be=>be.bvid!==de.bvid))',
           'const seenBvid=new Set(v.value.map(item=>item.bvid)),'
           'Te=(ge.item||[]).filter(de=>de.goto!=="ad"&&(de.goto!=="av"||!seenBvid.has(de.bvid)))'),
          ('K=()=>{!f.value&&h.value&&J(D.LOAD_MORE)', 'K=()=>{!l.value&&!f.value&&h.value&&J(D.LOAD_MORE)'),
          ('Q(wd,{key:0,"with-wrapper":!1,"item-num":20})',
           'Q(wd,{key:0,"with-wrapper":!1,"item-num":v.value.length?d(t):20,"show-loading-animation":!v.value.length})'),
          # The overflow menu is built from the sidebar's data-fold-key nodes.
          ('d(K).sidebar_selected_hide2_r?L("",!0):ye((m(),g("li",{key:0,"data-fold-key":"selected",'
           'class:"pages-item",onClickCapture:xe},[C(d(Ga),{class:"router-link",to:"/page/selected"},'
           '{default:ae(()=>[C(d(Yl)),y4,w4]),_:1})],544)),[[De,St("selected")]]),', ''),
          (r'selected:{label:"\u7CBE\u9009",icon:Yl,active:Ce.startsWith("/page/selected"),'
           'onClick:()=>{xe(),a.push("/page/selected")}},', ''),
          ('()=>K.value.sidebar_selected_hide2_r,', ''),
          ('d(K).sidebar_upload_hide_r?L("",!0):ye((m(),g("li",{key:1,"data-fold-key":"upload",'
           r'class:"settings-item",title:"\u6295\u7A3F",onClick:bt},[C(d(eu),{class:"ico-upload"}),'
           'O4],512)),[[De,St("upload")]]),', ''),
          (r'upload:{label:"\u6295\u7A3F",icon:eu,onClick:bt},', ''),
          ('()=>K.value.sidebar_upload_hide_r,', ''),
          (r'{key:"3",name:"\u70ED\u95E8",router:"HomeHots"},', ''),
          ('g("div",mI,[C(k,null,{default:ae(()=>[u("div",hI,',
           'g("div",mI,[C(k,{class:"bc-home-channels"},{default:ae(()=>[u("div",hI,'),
          ('d(Fe)?ye((m(),g("li",P4,', 'false?ye((m(),g("li",P4,'),
          ('d(h)?ye((m(),g("h3",{key:0,class:"home_activity ', 'false?ye((m(),g("h3",{key:0,class:"home_activity '),
          ('F=setTimeout(()=>v.value=!0,200),O()', 'F=setTimeout(()=>v.value=!0,200)'),
          ('visible:e.isShowPanel}', 'visible:e.isShowPanel&&(e.isShowHistory||e.keyword||e.isShowKb)}'),
          memo=('Pe(v.value,(me,pe)=>', '),128)),!d(p)||l.value?', HOME_KEYS, 'ge'))

    # Separate paths for combined search and the video tab. Keep non-game events.
    clean = '.filter(item=>!item.isAd&&!/(picture|video)_ad/.test(item.type))'
    patch("search.60206e83.js",
          ('c.value.show_search_ad', 'false', 2),
          ('j.value.show_search_ad', 'false'),
          ('const g=[...t.info];return i.value', 'const g=[...t.info]' + clean + ';return i.value'),
          ('const ke=ye.result||[];t.value=ke.map', 'const ke=(ye.result||[])' + clean + ';t.value=ke.map'),
          ('s.value=b(A,Vt.web_game)', 's.value=[]'),
          ('U.data=U.data.filter(T=>!T.game_base_id)', 'if(U)U.data=U.data.filter(T=>!T.game_base_id)'))

    # Only the dedicated right-column ad request and its view are removed.
    patch("index.2ab3be69.js",
          ('De({aid:j.aid,bvid:j.bvid});let Xe=await Z(j)', 'E.value=null,g.value=!1;let Xe=await Z(j)'))
    patch("player.262f2352.js",
          ('Q(Cw),Q(n5)', 'Q(n5)'),
          ('{showVipBanner:x}=rn(),S=ye(0)', 'x=ye(!1),S=ye(0)'))
    patch("Mine.1126090e.js",
          ('t("div",{class:"mine-right",onClick:V}', 'a(e).vipStatus&&t("div",{class:"mine-right",onClick:V}'))

    css = "render/assets/global.3659c5e2.css"
    theme = (ROOT / "theme.css").read_text(encoding="utf-8")
    check(theme.count("{") == theme.count("}") and "@import" not in theme and "url(" not in theme,
          "主题样式异常")
    result[css] = bytes(chunk(body, entries[css])) + b"\n" + theme.encode()
    return result


def pause_changes(entries, body):
    # Stop before emitting checking-for-update or fetching update metadata.
    # Return the same value the updater uses when inactive.
    updater = bytes(chunk(body, entries[UPDATER])).decode()
    for signature, replacement in [
        ("checkForUpdates()", f'this._logger.info("{PAUSE_MARK}"); return Promise.resolve(null);'),
        ("downloadUpdate(cancellationToken = new builder_util_runtime_1.CancellationToken())",
         "return Promise.resolve([]);"),
    ]:
        start = "\n    " + signature + " {"
        check(updater.count(start) == 1, "找不到唯一更新入口")
        left = updater.index(start) + len(start)
        right = updater.index("\n    }", left)
        updater = updater[:left] + "\n        " + replacement + updater[right:]
    settings = bytes(chunk(body, entries[SETTINGS])).decode()
    settings = edit(settings, r'_hoisted_10$2=createTextVNode("\u68C0\u67E5\u66F4\u65B0")',
                    '_hoisted_10$2=createTextVNode("更新已暂停")')
    settings = edit(settings, 'class:"about-button mr_sm",onClick:V},{default:withCtx(()=>[_hoisted_10$2])',
                    'class:"about-button mr_sm",disabled:true,title:"运行 ResumeUpdates.cmd 恢复更新"},{default:withCtx(()=>[_hoisted_10$2])')
    fetch = bytes(chunk(body, entries[FETCH])).decode()
    fetch = edit(fetch, 'return JSON.parse(buffer.toString());',
                 'return bcPauseDesktopPatches(JSON.parse(buffer.toString()));')
    return {UPDATER: updater.encode(), SETTINGS: settings.encode(),
            FETCH: (fetch + "\n" + PATCH_FILTER).encode()}


def build(data, *, paused=False, clean=True):
    check(sha(data) == ORIGINAL, "仅支持已核对的 1.21.1 原版资源")
    check(shutil.which("node.exe"), "找不到 node.exe，请安装 Node.js 并重新打开终端。还原不需要 Node.js。")
    header, entries, body = parse(data)
    updates = changes(entries, body) if clean else {}
    if paused:
        updates.update(pause_changes(entries, body))
    parts, cursor = [], 0
    for key, entry in sorted(entries.items(), key=lambda pair: int(pair[1]["offset"])):
        part = chunk(body, entry)
        if key in updates:
            part = updates[key]
            info = entry["integrity"]
            block = info["blockSize"]
            check(info["algorithm"] == "SHA256" and 0 < len(part) < block, "文件大小或校验算法异常")
            info.update(hash=sha(part), blocks=[sha(part)])
        entry.update(offset=str(cursor), size=len(part))
        parts.append(part)
        cursor += len(part)
    raw = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode()
    padded = raw + bytes(-len(raw) % 4)
    prefix = struct.pack("<4I", 4, len(padded)+8, len(padded)+4, len(raw))
    patched = b"".join([prefix, padded, *parts])
    # Check every file against its original bytes or the intended replacement.
    _, old, source = parse(data)
    _, new, target = parse(patched)
    check(old.keys() == new.keys() and len(target) == cursor, "文件目录校验失败")
    for name, item in new.items():
        expected = updates[name] if name in updates else chunk(source, old[name])
        actual = chunk(target, item)
        check(actual == expected and sha(actual) == item["integrity"]["hash"], f"内容校验失败：{name}")
    for name, code in updates.items():
        if name.endswith(".js"):
            subprocess.run(["node.exe", "--input-type=module", "--check"], input=code, check=True)
    print(f"已复核 {len(new)} 个文件，改动 {len(updates)} 个资源，JS 语法检查通过。")
    return patched


def ensure_closed():
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                             "if (Get-Process -Name '哔哩哔哩' -ErrorAction SilentlyContinue) { exit 10 }"])
    check(result.returncode != 10, "请完全退出哔哩哔哩（包括系统托盘），然后重试。")
    result.check_returncode()


def replace_file(path, data, expected):
    # Stage beside the destination so os.replace is a single volume operation.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".bili-clean-", delete=False) as temp:
        staging = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            staging.unlink(missing_ok=True)
            raise
    try:
        check(sha(staging.read_bytes()) == sha(data), "临时文件校验失败")
        ensure_closed()
        check(sha(path.read_bytes()) == expected, "客户端文件发生变化，已停止")
        os.replace(staging, path)
        check(sha(path.read_bytes()) == sha(data), "写入后校验失败，请检查备份")
    finally:
        staging.unlink(missing_ok=True)


def run(action):
    check(sys.platform == "win32" and os.environ.get("APPDATA"), "需要 Windows 和当前用户的 APPDATA 环境变量")
    check(sys.version_info >= (3, 12), "请使用 Python 3.12 或更高版本")
    check(not ASAR.is_symlink() and not RESOURCE.is_junction(), "资源路径异常")
    version_file = RESOURCE / ".version"
    check(version_file.is_file(), "没有找到热更新版本文件，请先运行一次客户端。详见 USAGE.md")
    version = version_file.read_text(encoding="utf-8-sig").strip()
    check(version == "1.21.1", f"当前热更新版本为 {version}，仅支持 1.21.1，未修改文件")
    check(ASAR.is_file(), f"未找到受支持的资源包 {ASAR.name}，未修改文件")
    data = ASAR.read_bytes()
    current = sha(data)
    record = json.loads(STATE.read_text()) if STATE.is_file() else {}
    installed = current != ORIGINAL and current in (record.get("patched"), record.get("previous"))
    check(current == ORIGINAL or installed, "资源指纹不匹配。若已打过补丁，请使用含原 backup 的工具目录。")
    paused = installed and PAUSE_MARK.encode() in data
    clean = installed and (not paused or b"bc-dynamic-channels" in data)
    print(f"{ASAR}\n界面精简：{'已应用' if clean else '未应用'}    更新暂停：{'已开启' if paused else '未开启'}\nSHA-256 {current}")
    if action == "status" or (action == "restore" and not installed):
        return
    if action == "resume-updates" and not paused:
        print("未暂停更新，无需写入。")
        return
    if action == "pause-updates":
        paused = True
    elif action == "resume-updates":
        paused = False
    if action == "apply" or (action == "check" and not installed):
        clean = True
    if installed:
        original = BACKUP.read_bytes()
        check(sha(original) == ORIGINAL, "备份校验失败，已停止")
    else:
        original = data
    if action == "restore" or (action == "resume-updates" and not clean):
        replace_file(ASAR, original, current)
        print("已还原并验证原包 SHA-256。")
        return
    patched = build(original, paused=paused, clean=clean)
    print("补丁 SHA-256", sha(patched))
    if action == "check":
        if installed:
            check(current == sha(patched), "当前补丁与工作区代码不同")
        print("只读检查通过，未写入文件。")
        return
    if current == sha(patched):
        print("已经是当前补丁，无需写入。")
        return
    ensure_closed()
    BACKUP.parent.mkdir(parents=True, exist_ok=True)
    if not BACKUP.exists():
        with BACKUP.open("xb") as out:
            out.write(original)
    check(sha(BACKUP.read_bytes()) == ORIGINAL, "备份校验失败，已停止")
    # During an upgrade either side of the atomic ASAR swap must be recoverable.
    record = {"original": ORIGINAL, "patched": sha(patched)}
    if installed:
        record["previous"] = current
    with tempfile.NamedTemporaryFile(dir=STATE.parent, mode="w", delete=False) as temp:
        json.dump(record, temp)
    os.replace(temp.name, STATE)
    replace_file(ASAR, patched, current)
    print("补丁已应用。原包备份在", BACKUP)
    print("更新检查已暂停，包括手动检查。运行 ResumeUpdates.cmd 恢复。" if paused else "已保留客户端原生更新机制。")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, epilog="status 查看状态 | check 只读检查 | apply 精简 | pause-updates 暂停更新 | resume-updates 恢复更新 | restore 全部还原")
    cli.add_argument("action", choices=["status", "check", "apply", "pause-updates", "resume-updates", "restore"])
    try:
        run(cli.parse_args().action)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        print("操作未完成。", error, file=sys.stderr)
        raise SystemExit(1)
