from pathlib import Path
folder=Path(__file__).parent
import types
def update_blockers(module):
    source=(folder/"beta11/docpilot_auto_engine.py").read_text(encoding="utf8")
    body=source[source.index("    def blockers("):source.index("    def attempt(")]
    body=body.replace("        if not monetary and", """        review = d._naming_issue(session, doc)
        if review:
            reasons.append(review)
        if not monetary and""")
    def compile_block(code):
        ns={}
        exec(compile("def factory(archive,d,duplicates,invoice_route):\n"+code+"\n    return blockers\n",
                     "docpilot_auto_engine.py","exec"),ns)
        return ns["factory"](None,None,None,None).__code__
    before=compile_block(body)
    policy=(folder/"auto_policy.txt").read_text(encoding="utf-8-sig")
    after=compile_block(body.replace("        for field in",policy+"\n        for field in").replace(
        "            if confidence.get(field", """            if recognized and confidence.get(field,{}).get('method') in accepted and confidence.get(field,{}).get('score',0.)>=.8:
                continue
            if confidence.get(field"""))
    assert before.co_freevars==after.co_freevars and after.co_code!=before.co_code
    def replace_code(co):
        if co.co_name=="blockers":
            for attr in ("co_code","co_consts","co_names","co_freevars","co_varnames"):
                assert getattr(co,attr)==getattr(before,attr),attr
            return after
        return co.replace(co_consts=tuple(replace_code(v) if isinstance(v,types.CodeType) else v for v in co.co_consts))
    assert any(getattr(x,'co_name','')=='blockers' for f in module.co_consts if isinstance(f,types.CodeType) for x in f.co_consts)
    return replace_code(module)

