import pytest


def pytest_addoption(parser):
    group = parser.getgroup('ckptd')
    group.addoption('--e2e', action='store_true', help='Run the Kata end-to-end tests')
    group.addoption('--rebuild-kata', action='store_true', help='Rebuild the Kata image before E2E tests')


def pytest_collection_modifyitems(config, items):
    if config.getoption('--e2e'):
        return
    disabled = pytest.mark.skip(reason='Pass --e2e to start disposable Kata guests')
    for item in items:
        if item.get_closest_marker('e2e'):
            item.add_marker(disabled)
