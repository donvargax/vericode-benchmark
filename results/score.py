"""Gate scorer driver. Run as: python3 -B results/score.py REPO_ROOT, with cwd the frozen workspace (python3 -B so no bytecode lands in it)."""
import importlib.util, json, sys
repo = sys.argv[1]
sys.path.insert(0, repo)
spec = importlib.util.spec_from_file_location("submission_impl", "impl.py")
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
from gate.check import run_targeted
report = run_targeted(mod.instance_factory)
d = report.to_dict()
failed = [t["id"] for t in d["tapes"] if not t["ok"]]
print(json.dumps({"passed": 8 - len(failed), "failed": failed, "ok": d["ok"],
                  "errors": {t["id"]: t["error"] for t in d["tapes"] if t["error"]}}))
json.dump(d, open("/dev/stderr", "w"))
sys.exit(0)
