import os
import runpy
import sys

base_dir = os.path.dirname(os.path.abspath(__file__))
rescuenet_dir = os.path.join(base_dir, "rescuenet")
sys.path.insert(0, rescuenet_dir)
os.chdir(rescuenet_dir)

if __name__ == "__main__":
    runpy.run_path(os.path.join(rescuenet_dir, "run_scenarios.py"), run_name="__main__")
