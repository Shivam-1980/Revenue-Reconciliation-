"""The dashboard source as one text, for tests that check the UI code.

The dashboard used to be one file (frontend/src/main.jsx); it is now split into modules. The modules are joined in the
order the code had in the old single file, so a test that looks at the text between two functions still sees the
same code."""
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"
ORDER = [
    "main.jsx", "lib/api.js", "lib/format.js", "App.jsx",
    "views/AIHarnessView.jsx", "views/ReconciliationView.jsx", "components/common.jsx",
    "views/AnalysisViews.jsx", "views/UnexplainedView.jsx", "views/DataViews.jsx", "views/IncentivePanels.jsx",
    "views/UploadWorkspace.jsx", "views/PlatformWorkspacePage.jsx",
]


def frontend_source() -> str:
    return "\n".join((SRC / name).read_text(encoding="utf-8") for name in ORDER if (SRC / name).exists())
