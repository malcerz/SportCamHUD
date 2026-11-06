import json, sys
T=r"C:\_DEV\SportCamHUD-generic"
V=r"F:\GoPro\2026-10-28\GX010405.MP4"; F=r"F:\GoPro\2026-10-28\2026-10-28_06-42-44.fit"
BASE={"TELEM_GENERIC_ENCODER":"amf_native"}
def run(label,frames,res="source",env=None,interval=300):
    e=dict(BASE); e.update(env or {})
    return {"label":label,"tree":T,"kind":"app","encoder":"generic","frames":frames,"resolution":res,"env":e,"mode":label,"interval":interval}
def prof(label,stage):
    return {"TELEM_GENERIC_HUD_PROFILE":rf"D:\SCH_GENERIC_P2E\{stage}\prof\{label}\w"}
def write(name,runs):
    json.dump({"video":V,"fit":F,"runs":runs},open(rf"D:\SCH_GENERIC_P2E\plan_{name}.json","w"),indent=1)
if __name__=="__main__":
    st=sys.argv[1]
    if st=="diag1":
        runs=[run("cont1800_prof",1800,env=prof("cont1800_prof","diag1"))]
        for s in (0,600,1200,3000):
            lab=f"seg{s}_prof"; runs.append(run(lab,300,env=dict(prof(lab,"diag1"),TELEM_GENERIC_HUD_START_FRAME=str(s))))
        write("diag1",runs)
