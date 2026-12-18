"""The interpreters the factory starts, by absolute path (0056 point 1).

A test or tool process is never started as a bare `node` or `python3`: a dependency that declares an executable of that
name would replace the interpreter. The gate image and the agent cell image share a base, so the paths are the same in
both.
"""

NODE = "/usr/local/bin/node"
PYTHON = "/usr/bin/python3"
BARE_NAMES = frozenset({"node", "python", "python3", "sh", "bash", "env"})  # what an argv may not start with
