import os, shutil, sys

src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")
for outdir in ("/output", os.path.join(os.getcwd(), "output")):
    try:
        os.makedirs(outdir, exist_ok=True)
        dst = os.path.join(outdir, "PREDICTED.json")
        shutil.copyfile(src, dst)
        print(os.path.getsize(dst))
        break
    except Exception:
        continue
else:
    print("0")
