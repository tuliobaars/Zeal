# SPDX-License-Identifier: MIT
"""test-speed.R: start-up speed: the app cache, the page cache, the
memoised catalog (zeal.app, zeal.templates)."""
from zeal import app, options, pipeline, templates


def test_the_page_is_built_once_for_plain_requests_always_for_requests_with_a_query():
    """R: test-speed.R › the page is built once for plain requests, always for requests with a query"""
    n = {"k": 0}

    def ui(request):
        n["k"] += 1
        return f"<div>page {n['k']}</div>"
    fast = app.fast_ui(ui, data_entry=lambda k: None)
    a = fast({"QUERY_STRING": ""})
    b = fast({"QUERY_STRING": ""})
    assert a == b and n["k"] == 1
    fast({"QUERY_STRING": "?_state_id_=abc"})  # e.g. a state to restore
    assert n["k"] == 2
    # switched off with the app cache
    with options.local(app_cache=False):
        assert app.fast_ui(ui) is ui
    # a static page is passed through
    assert app.fast_ui("<div>static</div>") == "<div>static</div>"


def test_the_app_cache_key_follows_the_settings_and_can_be_switched_off():
    """R: test-speed.R › the app cache key follows the settings and can be switched off"""
    k1 = app.app_key("bundled", {})
    assert isinstance(k1, str)
    assert app.app_key("bundled", {}) == k1
    assert app.app_key("synthetic", {"seed": 5}) != k1
    with options.local(color_mode="dark"):
        assert app.app_key("bundled", {}) != k1
    with options.local(refresh_cache=True):
        assert app.app_key("bundled", {}) is None
    with options.local(app_cache=False):
        assert app.app_key("bundled", {}) is None


def test_the_tlg_catalog_registry_is_built_once_per_session():
    """R: test-speed.R › the TLG Catalog registry is built once per session"""
    first = templates.canvas_catalog()
    again = templates.canvas_catalog()
    assert again == first
    from zeal.tlg import library
    assert library.templates() is library.templates()  # read once, then from memory
    ids = [t["id"] for t in templates.tlg_entries()]
    assert ids[:139] == [t["id"] for t in library.templates()]  # the 139 of the catalog, then the cardinal ones
    assert ids[139:] == [t["id"] for t in library.cardinal()["templates"]]


def test_clearing_the_cache_also_forgets_the_app(tmp_path):
    """R: test-speed.R › clearing the cache also forgets the app"""
    mem = {"app_cache": {"key": "k", "app": {}}, "app_caches": {"k": {}}}
    pipeline.clear_cache(cache_dir=tmp_path, memory_env=mem)
    assert "app_cache" not in mem and "app_caches" not in mem
