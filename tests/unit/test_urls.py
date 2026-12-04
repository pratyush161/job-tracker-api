import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location("_urls", pathlib.Path(__file__).resolve().parents[2] / "app/core/urls.py")
u = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(u)


def bad(value):
    try:
        u.validate_http_url(value)
    except ValueError:
        return True
    return False


def test_accepts_http_and_https_and_none():
    assert u.validate_http_url(None) is None
    assert u.validate_http_url("https://jobs.example.com/a?b=1#c") == "https://jobs.example.com/a?b=1#c"
    assert u.validate_http_url("HTTP://Example.com") == "HTTP://Example.com"


def test_rejects_dangerous_schemes_and_obfuscation():
    for v in ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,<script>1</script>", "vbscript:x",
              "file:///etc/passwd", "ftp://example.com", "java\tscript:alert(1)", " javascript:alert(1)",
              "//evil.example", "example.com/path", "https://", "http:///nohost", "https://exa mple.com",
              "https://example.com/\nX-Injected: 1", "mailto:a@b.c"]:
        assert bad(v), v
