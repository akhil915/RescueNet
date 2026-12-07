import os
import sys
import unittest

sys.path.insert(0, os.path.abspath("rescuenet"))
loader = unittest.TestLoader()
suite = loader.discover("rescuenet/tests")
runner = unittest.TextTestRunner(verbosity=2)
res = runner.run(suite)
sys.exit(0 if res.wasSuccessful() else 1)

