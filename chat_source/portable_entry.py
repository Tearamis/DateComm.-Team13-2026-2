"""Windows bundle entry point shared by the three launchers."""

from pathlib import Path
import sys


def main():
    name = Path(sys.executable).stem if getattr(sys, 'frozen', False) else 'UDP_Chat'
    if name == 'UDP_Server':
        from server import main as server_main
        server_main()
    elif name == 'UDP_Test':
        if '--images' in sys.argv:
            sys.argv.remove('--images')
            import benchmark_images  # This module runs the interactive GUI benchmark.
        else:
            import unittest
            import test_1to1
            import test_multi
            import test_app_chat

            loader = unittest.TestLoader()
            suite = unittest.TestSuite(loader.loadTestsFromModule(module)
                                       for module in (test_1to1, test_multi, test_app_chat))
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            sys.exit(not result.wasSuccessful())
    else:
        from chat_gui import main as chat_main
        chat_main()


if __name__ == '__main__':
    main()
