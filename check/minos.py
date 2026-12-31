# minos.py <app>   the lowest macOS each program file in the app asks for
import collections, subprocess, sys, os
c = collections.Counter()
for d, _, fs in os.walk(sys.argv[1]):
    for f in fs:
        p = os.path.join(d, f)
        if os.path.islink(p) or open(p, "rb").read(4) not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"): continue
        o = subprocess.run(["vtool", "-show-build", p], capture_output=True, text=True).stdout
        v = [l.split()[-1] for l in o.splitlines() if "minos" in l or l.strip().startswith("version")]
        c[v[0] if v else "?"] += 1
print("LOWEST MACOS", dict(c))
