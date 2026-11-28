import ghostshift
from ghostshift import engine, forecast, persistence, services, api  # noqa: F401


def test_package_imports_and_data_dir():
    assert ghostshift.DATA_DIR.name == "data"
    assert ghostshift.DATA_DIR.parent == ghostshift.PROJECT_ROOT
