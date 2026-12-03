import sys
import types
import pytest
from cryptography.fernet import Fernet
from app import secret_source as ss, crypto, security
from app.config import get_settings


def test_file_source_and_value_source(tmp_path):
    k = Fernet.generate_key().decode()
    f = tmp_path / "key"
    f.write_text(k + "\n")
    assert ss.resolve("X", file=str(f)) == (k, "file")
    assert ss.resolve("X", value=" abc ") == ("abc", "value")
    assert ss.resolve("X") == ("", "none")


def test_command_source_runs_without_shell_and_trims():
    k = Fernet.generate_key().decode()
    out, src = ss.resolve("X", command=f'"{sys.executable}" -c "print(\'{k}\')"')
    assert (out, src) == (k, "command")


def test_failures_are_closed_and_never_leak_secret_material(tmp_path):
    with pytest.raises(ss.SecretError) as e:
        ss.resolve("X", command=f'"{sys.executable}" -c "import sys; print(\'TOP-SECRET-VALUE\'); sys.exit(3)"')
    assert "TOP-SECRET-VALUE" not in str(e.value) and "failed" in str(e.value)
    with pytest.raises(ss.SecretError):
        ss.resolve("X", command="definitely-not-a-real-binary --x")
    with pytest.raises(ss.SecretError):
        ss.resolve("X", file=str(tmp_path / "missing"))
    empty = tmp_path / "empty"
    empty.write_text("  \n")
    with pytest.raises(ss.SecretError):
        ss.resolve("X", file=str(empty))
    with pytest.raises(ss.SecretError):
        ss.resolve("X", command=f'"{sys.executable}" -c "pass"')                  # prints nothing


def test_ambiguous_configuration_is_an_error(tmp_path):
    f = tmp_path / "k"
    f.write_text("v")
    with pytest.raises(ss.SecretError, match="only one"):
        ss.resolve("X", value="a", file=str(f))


def test_malformed_fernet_key_rejected_without_echo():
    with pytest.raises(ss.SecretError) as e:
        ss.validate_fernet_keys("not-a-key-SECRETISH")
    assert "SECRETISH" not in str(e.value)
    good = Fernet.generate_key().decode()
    assert ss.validate_fernet_keys(f"{good}, {good}") == [good.encode()] * 2


def test_crypto_loads_keys_from_a_file_and_rotation_still_works(tmp_path):
    s = get_settings()
    saved = (s.field_encryption_key, s.field_encryption_key_file)
    k_old, k_new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    f = tmp_path / "keys"
    try:
        s.field_encryption_key = ""
        f.write_text(k_old)
        s.field_encryption_key_file = str(f); crypto.reset_keys()
        token = crypto.encrypt_str("hello", "t.ctx")
        f.write_text(f"{k_new},{k_old}")                                             # rotation via the secret file
        crypto.reset_keys()
        assert crypto.decrypt_str(token, "t.ctx") == "hello"
        assert crypto.decrypt_str(crypto.encrypt_str("x", "t.ctx"), "t.ctx") == "x"
        f.write_text("garbage")
        crypto.reset_keys()
        with pytest.raises(ss.SecretError):
            crypto.encrypt_str("y", "t.ctx")                                         # malformed key -> refuse, not plaintext
    finally:
        s.field_encryption_key, s.field_encryption_key_file = saved
        crypto.reset_keys()


def test_jwt_secret_sources_and_production_minimum(tmp_path):
    mk = lambda **kw: types.SimpleNamespace(**{"jwt_secret": "", "jwt_secret_file": "", "jwt_secret_command": "", "environment": "prod", **kw})
    f = tmp_path / "jwt"
    f.write_text("x" * 40)
    assert security.load_jwt_secret(mk(jwt_secret_file=str(f))) == "x" * 40
    with pytest.raises(RuntimeError, match="must be set"):
        security.load_jwt_secret(mk())
    with pytest.raises(RuntimeError, match="too short"):
        security.load_jwt_secret(mk(jwt_secret="short"))
    assert len(security.load_jwt_secret(mk(environment="dev"))) >= 48               # dev: random per process
