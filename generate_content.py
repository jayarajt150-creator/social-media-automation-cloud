import sys, os
# Add scripts directory to import path
SCRIPT_DIR = os.path.join(os.path.dirname(__file__), 'scripts')
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
# Re-export everything from the actual module
from generate_content import *
