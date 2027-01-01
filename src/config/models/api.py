"""The canonical model registry API: catalog data, generated IDs and the download type.

Consumers import this module, not category catalogs. The package itself is a marker only.
"""

from .catalog import CATALOG_PATH as CATALOG_PATH
from .catalog import CATEGORIES as CATEGORIES
from .catalog import CATEGORY_LABELS as CATEGORY_LABELS
from .catalog import CHAT_CATEGORIES as CHAT_CATEGORIES
from .catalog import IDS_PATH as IDS_PATH
from .catalog import MODELS as MODELS
from .catalog import category_label as category_label
from .catalog import destination as destination
from .catalog import filename as filename
from .catalog import first_by_filename_prefix as first_by_filename_prefix
from .catalog import get as get
from .catalog import label_for_path as label_for_path
from .catalog import models_for as models_for
from .catalog import path as path
from .ids import ModelId as ModelId
from .types import ModelDownload as ModelDownload
