import os
import tempfile

# Tests run go_explore in subprocesses: they write facts to a throwaway database, never the machine's real one.
os.environ["EXPLORER_FACTS"] = os.path.join(tempfile.mkdtemp(), "facts.sqlite")  # never a value left in the shell
