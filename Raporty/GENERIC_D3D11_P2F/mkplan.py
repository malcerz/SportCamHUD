import json, sys
T=r"C:\_DEV\SportCamHUD-generic"
V=r"F:\GoPro\2026-10-28\GX010405.MP4"; F=r"F:\GoPro\2026-10-28\2026-10-28_06-42-44.fit"
def run(label,frames,w,res="source",interval=300):
    e={"TELEM_GENERIC_ENCODER":"amf_native"}
    if w: e["TELEM_CPU_WORKERS"]=str(w)
    return {"label":label,"tree":T,"kind":"app","encoder":"generic","frames":frames,"resolution":res,"env":e,"mode":label,"interval":interval}
def write(name,runs): json.dump({"video":V,"fit":F,"runs":runs},open(rf"D:\SCH_GENERIC_P2F\plan_{name}.json","w"),indent=1)
st=sys.argv[1]
if st=="s1":
    seq=[("w2",2),("w3",3),("w4",4),("w4",4),("w3",3),("w2",2)]
    write("s1",[run(f"S1_1800_{n}_r{i+1}",1800,w) for i,(n,w) in enumerate(seq)])
if st=="s2":
    seq=[("w3",3),("w4",4),("w4",4),("w3",3)]
    write("s2",[run(f"S2_6000_{n}_r{i+1}",6000,w,interval=600) for i,(n,w) in enumerate(seq)])
if st=="s3":
    write("s3",[run("S3_1080p300_auto",300,None,res="1080p"),run("S3_1080p300_w2",300,2,res="1080p"),run("S3_1080p300_w4",300,4,res="1080p")])
