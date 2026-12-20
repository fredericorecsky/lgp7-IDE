"""Run the editor: python -m editor"""

import logging

from editor.server import serve
from editor.settings import load_settings

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
serve(load_settings())
