import os

# Never let the test suite talk to a real, running PowerPoint (the COM
# worker of src/powerpoint.py starts lazily when the vocabulary is read).
os.environ.setdefault("PPVC_NO_POWERPOINT", "1")
