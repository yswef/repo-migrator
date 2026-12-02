# Developer: Yusuf Al-Hamzi (email not supplied)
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
  init: async()=>({version:'2.4.0',git:'git version 2.43',identity:{name:'',email:''},settings:{},steps:%s,ai_files:%s,reports:[],app_dir:'/x',authenticated:true,auth_user:{login:'me'}}),
  login: async(token)=>({ok:true,user:{login:'me'}}), logout: async()=>({ok:true}),
  save_settings: async()=>true, browse: async()=>'/tmp/x', identity_for: async()=>({name:'Me',email:'me@example.com'}),
  github_user: async()=>({ok:true,user:{login:'me',id:1,name:'Me',noreply:'1+me@users.noreply.github.com'}}),
  list_repositories: async()=>({ok:true,login:'me',github:[{source:'github',name:'project',full_name:'me/project',owner:'me',permissions_admin:true,url:'https://github.com/me/project',private:true,archived:false,stars:4,forks:1,description:'Demo repo',topics:['python'],tags:[],tag_count:null,recommendations:[]}],local:[{source:'local',name:'sample',path:'/tmp/sample',tags:['v1.0.0'],tag_count:1,branches:1,commit_count:2,recommendations:[]},{source:'local',name:'second',path:'/tmp/second',tags:[],tag_count:0,branches:1,commit_count:1,recommendations:[]}],errors:[]}),
  preview_local_merge: async(paths,destination,name,email,skip)=>({ok:true,destination,skip_generated:skip,history_note:'snapshot plan',imports:paths.map((path,i)=>({name:i?'second':'sample',path,folder:i?'second':'sample',file_count:3,size_bytes:1024,commit_count:2}))}),
  merge_local_repositories: async(paths,destination)=>({ok:true,destination,commits_created:paths.length,history_note:'Snapshots only'}),
  preview_repository_cleanup: async(names,action)=>({ok:true,action,items:names.map(full_name=>({full_name,name:'project',description:'Demo repo',private:true,stars:4,forks:1,changes:action==='delete'?{delete:true}:{archived:true},confirmation_phrase:action==='delete'?'DELETE '+full_name:''}))}),
  apply_repository_cleanup: async(names,action,reviewed,confirmation)=>({ok:true,action,results:names.map(full_name=>({full_name,ok:true,deleted:action==='delete'})),success_count:names.length,failure_count:0}),
  repository_details: async()=>({ok:true,source:'local',name:'sample',path:'/tmp/sample',tags:['v1.0.0'],tag_count:1,branches:1,commit_count:2,commits:[],recommendations:[]}),
  repository_quality: async()=>({ok:true,source:'local',name:'sample',score:82,coverage:100,summary:{pass:1,warning:1,fail:0,unknown:0,info:0},checks:[{key:'readme',status:'pass',weight:18,points:18,detail:'README.md'},{key:'version_tags',status:'warning',weight:18,points:9,detail:'0/1'}]}),
  add_repository_tags: async()=>({ok:true,created:['v2.0.0'],existing:[],failed:[],target:'HEAD',sha:'abc123'}),
  local_commit_diff: async()=>({ok:true,diff:'sample diff'}),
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
    pg.click("[data-tab=source]"); pg.fill("#srcPath", str(repo)); pg.click("#analyzeBtn"); time.sleep(1.2)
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
    pg.click("[data-tab=manager]"); pg.click("#loadRepos"); pg.wait_for_selector("[data-repo-quality]")
    pg.locator("#repoList [data-repo-quality]").nth(1).click(); pg.wait_for_selector("#qualityResult .quality-row")
    assert pg.locator("#qualityResult .quality-row").count() == 2, "quality results not rendered"
    pg.locator("#repoTagFile").set_input_files({"name":"tags.txt","mimeType":"text/plain","buffer":b"v2.0.0\n"})
    pg.wait_for_function("document.querySelector('#repoTagInput').value.includes('v2.0.0')")
    pg.click("#addRepoTags"); pg.wait_for_function("document.querySelector('#managedTagList').textContent.includes('v2.0.0')")
    print("manager quality rows:", pg.locator("#qualityResult .quality-row").count(), "| tags:", pg.inner_text("#managedTagList"))
    pg.locator("#repoList [data-merge-select]").nth(0).check(); pg.locator("#repoList [data-merge-select]").nth(1).check()
    pg.fill("#mergeDestination", "/tmp/combined"); pg.fill("#mergeName", "Me"); pg.fill("#mergeEmail", "me@example.com")
    pg.click("#previewMerge"); pg.wait_for_selector("#mergeReviewed")
    assert pg.locator("#buildWorkspace").is_disabled(), "workspace build should require review"
    pg.check("#mergeReviewed"); assert not pg.locator("#buildWorkspace").is_disabled(), "workspace review did not unlock build"
    pg.locator("#repoList [data-clean-select]").first.check(); pg.select_option("#cleanupAction", "delete")
    pg.click("#previewCleanup"); pg.wait_for_selector("#cleanupTypedConfirm")
    assert pg.locator("#applyCleanup").is_disabled(), "delete should require typed confirmation"
    pg.check("#cleanupReviewed"); pg.fill("#cleanupTypedConfirm", "wrong")
    assert pg.locator("#applyCleanup").is_disabled(), "wrong delete phrase should remain blocked"
    pg.fill("#cleanupTypedConfirm", "DELETE me/project")
    assert not pg.locator("#applyCleanup").is_disabled(), "exact delete phrase should enable reviewed cleanup"
    b.close()
print("JS errors:", errs or "none")
# End developer signature: Yusuf Al-Hamzi (email not supplied)
