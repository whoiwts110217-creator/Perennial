import unittest, tempfile, sys
from pathlib import Path
from unittest.mock import patch
from bootstrap import BootstrapError
from python_environment import match_wheels, rebuild, digest_plan, wheel_plan

class EnvironmentTests(unittest.TestCase):
    def test_match(self):
        match_wheels({'pip':'25.1','my-package':'1.0'},{'wheels':[{'filename':'my_package-1.0-py3-none-any.whl'}]})
    def test_missing(self):
        with self.assertRaises(BootstrapError): match_wheels({'pip':'25.1','demo':'1.0'},{'wheels':[]})
    def test_extra(self):
        with self.assertRaises(BootstrapError): match_wheels({'pip':'25.1'},{'wheels':[{'filename':'demo-1.0-py3-none-any.whl'}]})
    def test_version(self):
        with self.assertRaises(BootstrapError): match_wheels({'pip':'25.1','demo':'1.0'},{'wheels':[{'filename':'demo-2.0-py3-none-any.whl'}]})
    def test_empty(self): match_wheels({'pip':'25.1'},wheel_plan({'schema':'perennial.wheel_lock.v1','wheels':[]},'.'))
    def test_approval_and_runtime_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            s=Path(d)/'source'; s.mkdir(); dest=Path(d)/'dest'
            lock={'schema':'perennial.wheel_lock.v1','wheels':[]}
            m={'schema':'perennial.python_environment.v1','runtime':{'test':'fake'},'packages':{'pip':'25.1'},'wheel_lock':lock,'wheel_plan_sha256':digest_plan(wheel_plan(lock,s)),'baseline_pip_check':True}
            with self.assertRaises(BootstrapError): rebuild(m,s,sys.executable,dest,'0'*64)
            with patch('python_environment.run',return_value='{"runtime":{"test":"different"}}'):
                with self.assertRaises(BootstrapError): rebuild(m,s,sys.executable,dest,digest_plan(m))
            self.assertFalse(dest.exists())
    def test_failure_marker(self):
        with tempfile.TemporaryDirectory() as d:
            s=Path(d)/'source'; s.mkdir(); dest=Path(d)/'dest'
            lock={'schema':'perennial.wheel_lock.v1','wheels':[]}
            m={'schema':'perennial.python_environment.v1','runtime':{'test':'fake'},'packages':{'pip':'25.1'},'wheel_lock':lock,'wheel_plan_sha256':digest_plan(wheel_plan(lock,s)),'baseline_pip_check':True}
            with patch('python_environment.run',side_effect=['{"runtime":{"test":"fake"}}',BootstrapError('test failure')]):
                with self.assertRaises(BootstrapError): rebuild(m,s,sys.executable,dest,digest_plan(m))
                self.assertTrue((dest/'INCOMPLETE').exists())
                with self.assertRaises(FileExistsError): rebuild(m,s,sys.executable,dest,digest_plan(m))
