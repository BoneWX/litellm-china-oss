from litellm.proxy.proxy_server import app

paths = tuple(getattr(route, "path", "") for route in app.routes)

assert len(paths) > 100
assert not any(
    path == "/ui" or path.startswith("/ui/") or path in {"/_next", "/litellm-asset-prefix/_next"} for path in paths
)
