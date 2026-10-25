"""The i23 harness imports its siblings by bare name (`from i23_lib import ...`)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
