"""Loads ui/index.html in headless Chromium with a mocked pywebview API (real core analysis) and checks rendering."""
import json, sys, tempfile, os, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["HOME"] = tempfile.mkdtemp()
import make_fixture as fx
from core import analyzer, patterns as P
from core.gitutil import run_git
from playwright.sync_api import sync_playwright

root = tempfile.mkdtemp(); repo = fx.build(root)
mirror = Path(root, "m.git"); run_git(["clone", "--mirror", str(repo), str(mirror)])
scan = analyzer.scan(mirror, {"name": "Me", "email": "me@example.com"})
scan["identity"] = {"name": "Me", "email": "me@example.com"}
mock = """
window.__scan = %s;
let jstate='idle', jresult=null;
window.pywebview = {api:{
  init: async()=>({version:'2.2.0',git:'git version 2.43',identity:{name:'',email:''},settings:{},steps:%s,ai_files:%s,reports:[],app_dir:'/x',authenticated:true,auth_user:{login:'me'}}),
  login: async(token)=>({ok:true,user:{login:'me'}}), logout: async()=>({ok:true}),
  save_settings: async()=>true, browse: async()=>'/tmp/x', identity_for: async()=>({name:'Me',email:'me@example.com'}),
  github_user: async()=>({ok:true,user:{login:'me',id:1,name:'Me',noreply:'1+me@users.noreply.github.com'}}),
  start: async(kind,p)=>{ window.__last={kind,p}; jstate='done'; jresult = kind==='analyze'? window.__scan : {clone:'/o/clean',backup:'/o/b.bundle',report:'/r.json',sha_map:'/m.csv',warnings:['w1'],dry_run:false,stats:{commits_in:9,commits_out:6,merges_converted:1,merges_kept:1,side_commits_removed:2,tags_kept:2,paths_removed_total:3}}; return {ok:true}; },
  poll: async()=>({events:[{t:'log',level:'info',msg:'hello'},{t:'step',index:0,key:'preflight',percent:0}],next:2,state:jstate,result:jresult}),
  cancel: async()=>true, open_path: async()=>true
}};
window.dispatchEvent(new Event('pywebviewready'));
""" % (json.dumps(scan), json.dumps(["preflight","prepare","select","rewrite","verify","push","verify_push","local_copy","retire","report"]), json.dumps(P.DEFAULT_AI_FILES))
errs = []
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1240, "height": 880})
    pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
    pg.goto("file://" + str(Path("ui/index.html").resolve())); pg.add_script_tag(content=mock); time.sleep(0.5)
    pg.fill("#srcPath", str(repo)); pg.click("#analyzeBtn"); time.sleep(1.2)
    print("errs so far:", errs, "| anaErr:", pg.inner_text("#anaErr")[:200], "| btn:", pg.inner_text("#analyzeBtn"))
    assert pg.is_visible("#scanOut"), "scan not shown"
    print("score:", pg.text_content("#ringTxt"), "| findings:", pg.locator("#findList .find").count(), "| branches rows:", pg.locator("#brTable tr").count())
    pg.screenshot(path="/tmp/ui_source_ar.png", full_page=True)
    pg.click("[data-tab=options]"); pg.fill("#targetUrl", "https://github.com/me/new.git"); time.sleep(0.2)
    pg.screenshot(path="/tmp/ui_options_ar.png", full_page=True)
    pg.check("#cConfirm"); pg.click("#startBtn"); time.sleep(1.2)
    print("params:", json.dumps({k: v for k, v in pg.evaluate("window.__last.p").items() if k in ("branches","primary","history_mode","target_policy","strip_ai_files")}))
    print("result shown:", pg.locator("#runResult .okbox").count())
    pg.screenshot(path="/tmp/ui_run_ar.png", full_page=True)
    pg.click("#langBtn"); time.sleep(0.3); pg.click("[data-tab=source]"); pg.screenshot(path="/tmp/ui_source_en.png", full_page=True)
    print("lang/dir:", pg.evaluate("document.documentElement.lang+'/'+document.documentElement.dir"))
    b.close()
print("JS errors:", errs or "none")
