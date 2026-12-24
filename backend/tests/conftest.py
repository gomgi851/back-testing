import os
import tempfile

# Must run before any `app` import: tests never touch the network or the real cache.
os.environ["BT_SKIP_SYMBOL_REFRESH"] = "1"
os.environ["BT_DATA_DIR"] = tempfile.mkdtemp(prefix="bt-test-")
os.environ["BT_PREWARM_RANKING"] = "0"
os.environ["BT_REFRESH"] = "0"
