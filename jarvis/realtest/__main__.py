import os
import tempfile

# before anything of Jarvis is imported: the test keeps its own chat history, never yours
os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(prefix="jarvis-realtest-"), "realtest.db")

from .run import main  # noqa: E402

raise SystemExit(main())
