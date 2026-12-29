"""The downloader of the pinned models: only complete, genuine files count, a dropped connection is repeated."""
from __future__ import annotations

import hashlib

import pytest

from scripts.setup import install_ema_model as ema, install_sentence_model as meaning, install_stt_model as stt, pinned_model


@pytest.fixture(params=[stt, ema, meaning], ids=["speech recognition", "ema voice", "sentence model"])
def shop(request, tmp_path, monkeypatch):
    """Two small files instead of the real ones; `shop.sent` is what the server delivers."""
    installer = request.param
    content = {"tokens.txt": b"a 1", "lm/2gram.fst": b"lm"}
    monkeypatch.setattr(installer, "TARGET", tmp_path)
    monkeypatch.setattr(installer, "FILES", {name: hashlib.sha256(data).hexdigest() for name, data in content.items()})
    monkeypatch.setattr(pinned_model.time, "sleep", lambda _s: None)

    class Shop:
        main = staticmethod(installer.main)
        sent = dict(content)
        failures = 0

        def __init__(self) -> None:
            self.asked: list[str] = []

        def download(self, url, target, *, insecure=False, expected_sha256=None):
            self.asked.append(url)
            if self.failures:
                self.failures -= 1
                raise ConnectionResetError("dropped")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.sent[url.split(f"{installer.BASE}/")[1]])

    shop = Shop()
    monkeypatch.setattr(pinned_model, "_download", shop.download)
    return shop


def test_everything_is_fetched(shop):
    assert shop.main([]) == 0
    assert len(shop.asked) == 2


def test_the_models_come_from_one_fixed_revision():
    for model in (stt, meaning):
        assert model.REVISION in model.BASE and "/main" not in model.BASE
    assert ema.BASE.endswith("/v0.1.0")


def test_a_file_may_have_another_name_there(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(pinned_model, "_download", lambda url, target, **_: asked.append((url, target.name)))
    pinned_model.PinnedModel("m", tmp_path, "https://a.b", meaning.FILES, meaning.KEPT_AS).install()
    assert asked[0] == ("https://a.b/onnx/model_int8.onnx", "model.onnx") and len(asked) == len(meaning.FILES)


def test_a_dropped_connection_is_tried_again(shop):
    shop.failures = 2
    assert shop.main([]) == 0


def test_a_connection_that_never_works_is_an_error(shop):
    shop.failures = 99
    with pytest.raises(OSError):
        shop.main([])


def test_a_file_with_other_content_is_reported(shop, capsys):
    shop.sent = {**shop.sent, "tokens.txt": b"something else"}
    assert shop.main([]) == 1
    assert "tokens.txt" in capsys.readouterr().out


@pytest.mark.parametrize("shop", [stt], indirect=True)
def test_the_language_model_can_be_left_out(shop):
    assert shop.main(["--no-lm"]) == 0
    assert not (stt.TARGET / "lm").exists()
    assert shop.main(["--verify"]) == 1
