"""Import every model so the metadata is complete (Alembic, tests)."""

from .kernel import models as kernel_models  # noqa: F401
from .kernel.base import TENANT_TABLES, Base
from .modules.conn import models as conn_models  # noqa: F401
from .modules.gl import models as gl_models  # noqa: F401
from .modules.gst import models as gst_models  # noqa: F401
from .modules.hr import models as hr_models  # noqa: F401
from .modules.inv import models as inv_models  # noqa: F401
from .modules.ledger import models as ledger_models  # noqa: F401
from .modules.mfg import models as mfg_models  # noqa: F401
from .modules.o2c import models as o2c_models  # noqa: F401
from .modules.org import models as org_models  # noqa: F401
from .modules.p2p import models as p2p_models  # noqa: F401
from .modules.proj import models as proj_models  # noqa: F401

__all__ = ["TENANT_TABLES", "Base"]
