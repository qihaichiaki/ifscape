"""Two project copies with one ID, separate live state and a post-Studio CLI run."""
from __future__ import annotations
import argparse
from pathlib import Path
import tempfile

from browser import browser, cli, page_for, require, server, shot, scratch_dir, write_json
from toolchain.projects.project import Project, VERSION


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--reuse", action="store_true")
    args=p.parse_args()
    a,b=[Project.load(str(path)) for path in (args.a,args.b)]
    require(a.id==b.id and a.copy_id!=b.copy_id, "Use two distinct copies of the same game ID")
    da,db=[project.build_dir("web", None, True) for project in (a,b)]
    with tempfile.TemporaryDirectory(prefix="sessions-", dir=scratch_dir()) as tmp, browser() as web:
        root=Path(tmp)
        with server(a.path,root,build_dir=da,use_build=args.reuse) as first, \
                server(b.path,root,build_dir=db,use_build=args.reuse) as second:
            page,errors=page_for(web,first)
            other,issues=page_for(web,second)
            sessions=cli("studio","sessions",env=first.env)["sessions"]
            require(len(sessions)==2 and len(set(row["copy"] for row in sessions))==2, "same-ID collision")
            key="head" if "head" in first.state(True)["document"]["values"]["entities"] else "pilot"
            page.locator(f'[data-node="{key}"]').click()
            page.wait_for_selector('input[data-path$="/position"]')
            page.wait_for_timeout(300)
            require(first.state()["selection"]==key and not second.state()["selection"], "Selection leaked")
            failure=first.cli("op","--op","select","--args",'{"id":""}',"--base",1,"--copy",b.copy_id,code=1)
            require(failure["error"]["code"]=="wrong_session",failure)
            result=first.op("step",{"frames":61})
            require(result["result"]["frame"]==61 and second.state()["frame"]==0, "Clocks leaked")
            shot(page,args.reports/"first.png")
            shot(other,args.reports/"second.png")
            require(not errors and not issues,(errors,issues))
            page.close()
            other.close()
        require(not cli("studio","sessions",env=first.env)["sessions"],"Leaked registry")
        require(first.cli("state",code=1)["error"]["code"]=="no_session","Stale session")
        outcome=cli("build",a.path,"--dev","-p","web","--build-dir",db,"--no-build",code=1)
        require(outcome["error"]["code"]=="wrong_build", "Cross copy build accepted")
        # A plain CLI test still works after both editor processes exit.
        sample=next((a.path/"tests").glob("*.json"))
        result=cli("test",a.path,"--dev","-p","web","--build-dir",da,"--no-build","--script",sample,
                   "--report",root/"post-studio.json")
        require(result["passed"]==1,"Post-Studio test failed")
        summary={"ok":True,"engine":VERSION,"id":a.id,"copies":2,"independentFrames":[61,0],
                 "crossCopyRejected":True,"staleSessionRejected":True,"afterClose":sample.name,
                 "binariesIdentical":first.info["stamp"]==second.info["stamp"],"browser":web.version}
        write_json(args.reports/"sessions.json",summary)
        print(summary)


if __name__=="__main__":
    main()
