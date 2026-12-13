"""Keep the real comparison CLI's output inside the PMPL workspace."""
import os
from pathlib import Path
import runpy

script = Path.cwd() / "scripts/compare_review_sizes.py"
main = runpy.run_path(str(script))["main"]
main.__globals__["BACKEND_DIR"] = Path(os.environ["CAFIND_PMPL_WORKDIR"])
main()

